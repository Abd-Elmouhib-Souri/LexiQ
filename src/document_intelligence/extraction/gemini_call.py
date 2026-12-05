"""Une seule couche d'appel à Gemini 3 pour DS3, avec la trace de chaque appel (D115, cahier des charges §7.1).

Les deux appels de DS3 (champs d'un document, D44/D112 ; lignes d'une grille, D114) passent par `call_gemini`, qui :
- appelle le modèle fixé (`gemini-3.5-flash`, un Gemini 3 stable ; `GEMINI_MODEL` dans le .env pour en changer) avec
  la sortie JSON imposée, la température (0 par défaut, `DS3_GEMINI_TEMPERATURE`) et le niveau de réflexion
  (`DS3_GEMINI_THINKING` : minimal, low, medium, high ; `low` par défaut, mesuré dans D115) ;
- double un appel bloqué : sans réponse après 8 s (`DS3_GEMINI_RELANCE_S`), une deuxième requête part sans couper la
  première, une troisième à 16 s, et la première réponse arrivée est gardée (45 s au plus en tout) ; une erreur
  passagère (429, 5xx, délai) lance la requête suivante tout de suite ; une erreur définitive (clé refusée, requête
  invalide) arrête tout ;
- mesure la latence et lit dans la réponse le modèle qui a répondu et les jetons (entrée, sortie, réflexion) ;
- estime le coût au tarif payant publié (la réflexion est payée comme la sortie) ; 0 sur le niveau gratuit ;
- garde la trace : en mémoire pour l'évaluation (`collect_traces`), et dans un fichier JSONL si `DS3_TRACE_DIR` est
  défini. La trace contient l'empreinte SHA-256 et la taille du prompt et de la réponse, **jamais leur texte**, sauf si
  `DS3_TRACE_TEXT=1` (poste local seulement : le texte d'un document ne doit jamais être commité, NDA).
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import importlib
import json
import logging
import os
import time
from collections.abc import Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass
from datetime import datetime, timezone  # timezone.utc, pas datetime.UTC (3.11) : poste DS1/OCR en 3.10
from pathlib import Path
from typing import Any, Final

from src.document_intelligence.extraction.cache import ExtractionCache


log = logging.getLogger(__name__)

DEFAULT_MODEL: Final = "gemini-3.5-flash"
"""Gemini 3 stable (et non l'alias `gemini-flash-latest`, dont le modèle réel ne peut pas être relu dans la réponse)."""

THINKING_LEVELS: Final = ("minimal", "low", "medium", "high")
THINKING_ENV: Final = "DS3_GEMINI_THINKING"
DEFAULT_THINKING: Final = "low"
"""Mesuré le 30/11 sur les 8 fiches fictives (D115) : mêmes 120/120 champs, 0 invention, qu'avec le réglage du modèle
(medium), pour une médiane Gemini de 3,9 s au lieu de 11,6 s et un coût divisé par 3."""
TEMPERATURE_ENV: Final = "DS3_GEMINI_TEMPERATURE"
HEDGE_ENV: Final = "DS3_GEMINI_RELANCE_S"
DEFAULT_HEDGE_S: Final = 8.0
"""Mesuré les 30/11 et 01/12 (D115) : en réflexion `low`, un appel normal prend 3 à 6 s, mais certains restent bloqués
30 à 47 s côté Google, au hasard, parfois deux fois de suite. Après 8 s sans réponse, DS3 lance une deuxième requête
sans couper la première, puis une troisième à 16 s, et garde la première réponse arrivée (requêtes doublées)."""
MAX_ATTEMPTS: Final = 3
DEADLINE_S: Final = 45.0
RETRYABLE_CODES: Final = frozenset({408, 429, 500, 502, 503, 504})
DEFAULT_TEMPERATURE: Final = 0.0
"""Google recommande 1.0 pour Gemini 3 ; DS3 garde 0 parce que c'est le réglage mesuré (0 invention sur toutes les
évaluations du 29-30/11) ; `DS3_GEMINI_TEMPERATURE` permet de mesurer 1.0 avant d'en changer (D115)."""
TRACE_DIR_ENV: Final = "DS3_TRACE_DIR"
TRACE_TEXT_ENV: Final = "DS3_TRACE_TEXT"

# Tarif payant publié par Google (USD par million de jetons : entrée, sortie réflexion comprise), relevé le 30/11/2026
# sur https://ai.google.dev/gemini-api/docs/pricing. À mettre à jour si le modèle ou le tarif change ; remplaçable par
# DS3_PRIX_ENTREE_USD et DS3_PRIX_SORTIE_USD (par million de jetons).
PRICES_USD_PER_M: Final[dict[str, tuple[float, float]]] = {"gemini-3.5-flash": (1.50, 9.00)}


class GeminiError(Exception):
    """Gemini n'a pas pu répondre, ou sa réponse ne respecte pas le format demandé."""


@dataclass(frozen=True)
class CallTrace:
    """Trace d'un appel à Gemini : rien du document, seulement des mesures et des empreintes."""

    at: str
    purpose: str  # fiche_de_paie, contrat_travail, facture, grille_salaires
    model_requested: str
    model_version: str | None  # le modèle qui a répondu, tel que l'API le donne
    thinking_level: str
    temperature: float
    attempt: int  # 1, 2 ou 3 : requête doublée après un appel bloqué ou une erreur passagère
    abandoned: bool  # une autre tentative a répondu avant : résultat inconnu, peut être facturée
    latency_ms: int
    prompt_tokens: int | None
    output_tokens: int | None
    thinking_tokens: int | None
    cost_usd: float | None  # au tarif payant ; None si le tarif du modèle n'est pas connu
    prompt_sha256: str
    prompt_chars: int
    response_sha256: str | None
    response_chars: int
    ok: bool
    cached: bool = False  # réponse servie depuis le cache (PR #48) : aucun appel, aucun jeton, coût 0
    error: str | None = None  # catégorie sûre (type d'exception, code HTTP), jamais le message libre (revue DS1)


# Collecteurs ouverts dans le contexte d'exécution courant (revue DS1 de la PR #126) : deux requêtes traitées en
# même temps dans deux fils ne mélangent jamais leurs traces ; une collecte imbriquée reçoit aussi les appels du bloc
# intérieur, dans le même contexte.
_collectors: contextvars.ContextVar[tuple[list[CallTrace], ...]] = contextvars.ContextVar("ds3_gemini_collectors",
                                                                                      default=())


@contextlib.contextmanager
def collect_traces() -> Iterator[list[CallTrace]]:
    """Recueille les traces des appels faits dans le bloc, dans ce contexte d'exécution seulement (évaluation)."""
    traces: list[CallTrace] = []
    token = _collectors.set((*_collectors.get(), traces))
    try:
        yield traces
    finally:
        _collectors.reset(token)


def thinking_level() -> str:
    level = (os.getenv(THINKING_ENV) or "").strip().lower() or DEFAULT_THINKING
    if level not in THINKING_LEVELS:
        raise GeminiError(f"{THINKING_ENV}={level!r} : valeurs possibles {', '.join(THINKING_LEVELS)}.")
    return level


def temperature() -> float:
    raw = (os.getenv(TEMPERATURE_ENV) or "").strip()
    try:
        value = float(raw) if raw else DEFAULT_TEMPERATURE
    except ValueError as exc:
        raise GeminiError(f"{TEMPERATURE_ENV}={raw!r} : nombre attendu (0 à 2).") from exc
    if not 0.0 <= value <= 2.0:
        raise GeminiError(f"{TEMPERATURE_ENV}={raw!r} : nombre attendu (0 à 2).")
    return value


def hedge_delay() -> float:
    raw = (os.getenv(HEDGE_ENV) or "").strip()
    try:
        value = float(raw) if raw else DEFAULT_HEDGE_S
    except ValueError as exc:
        raise GeminiError(f"{HEDGE_ENV}={raw!r} : nombre de secondes attendu.") from exc
    if value <= 0:
        raise GeminiError(f"{HEDGE_ENV}={raw!r} : nombre de secondes attendu.")
    return value


def _retryable(exc: BaseException) -> bool:
    """Appel bloqué (délai dépassé) ou erreur passagère de l'API ; jamais une clé refusée ni une requête invalide."""
    code = getattr(exc, "code", None)
    return "timeout" in type(exc).__name__.lower() or (isinstance(code, int) and code in RETRYABLE_CODES)


def price(model: str) -> tuple[float, float] | None:
    entree, sortie = os.getenv("DS3_PRIX_ENTREE_USD"), os.getenv("DS3_PRIX_SORTIE_USD")
    if entree and sortie:
        return float(entree), float(sortie)
    return PRICES_USD_PER_M.get(model)


def _usage(response: Any) -> tuple[int | None, int | None, int | None]:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return None, None, None
    return (getattr(usage, "prompt_token_count", None), getattr(usage, "candidates_token_count", None),
            getattr(usage, "thoughts_token_count", None))


def _cost(model: str, prompt: int | None, output: int | None, thinking: int | None) -> float | None:
    rates = price(model)
    if rates is None or prompt is None:
        return None
    paid_output = (output or 0) + (thinking or 0)  # la réflexion est facturée comme la sortie
    return round((prompt * rates[0] + paid_output * rates[1]) / 1_000_000, 6)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _record(trace: CallTrace, prompt: str, text: str | None, detail: str | None = None) -> None:
    for traces in _collectors.get():
        traces.append(trace)
    folder = os.getenv(TRACE_DIR_ENV)
    if not folder:
        return
    entry: dict[str, Any] = asdict(trace)
    if os.getenv(TRACE_TEXT_ENV) == "1":  # diagnostic local explicite (NDA) : texte et message d'erreur libres
        entry["prompt"], entry["response"], entry["error_detail"] = prompt, text, detail
    try:
        path = Path(folder)
        path.mkdir(parents=True, exist_ok=True)
        with (path / f"ds3_gemini_{trace.at[:10]}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        log.exception("Trace Gemini non écrite dans %s", folder)  # la trace ne doit jamais casser la réponse


def default_client() -> Any:
    genai = importlib.import_module("google.genai")  # chargé ici : les tests n'en ont pas besoin
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise GeminiError("GEMINI_API_KEY absente : la mettre dans le fichier .env (jamais dans le code).")
    return genai.Client(api_key=key)


@dataclass
class _Attempt:
    number: int
    started: float
    future: Future[Any]


def error_category(failure: BaseException) -> str:
    """Catégorie sûre d'une erreur : type d'exception et code HTTP éventuel. Le message libre n'est jamais gardé par
    défaut : un message du SDK ou de l'API peut reprendre des éléments de la requête (revue DS1 de la PR #126)."""
    code = getattr(failure, "code", None)
    return type(failure).__name__ + (f" (code {code})" if isinstance(code, int) else "")


def _trace(prompt: str, purpose: str, name: str, level: str, temp: float, attempt: _Attempt, response: Any,
           failure: BaseException | None, *, abandoned: bool = False) -> tuple[CallTrace, str | None]:
    latency = int((time.perf_counter() - attempt.started) * 1000)
    text = getattr(response, "text", None) if response is not None else None
    prompt_tokens, output_tokens, thinking_tokens = _usage(response)
    version = getattr(response, "model_version", None) if response is not None else None
    error = error_category(failure) if failure is not None else None
    if abandoned:
        error = "abandonnée : une autre tentative a répondu avant"
    trace = CallTrace(
        at=datetime.now(timezone.utc).isoformat(timespec="seconds"), purpose=purpose, model_requested=name,
        model_version=version if isinstance(version, str) else None, thinking_level=level, temperature=temp,
        attempt=attempt.number, abandoned=abandoned, latency_ms=latency, prompt_tokens=prompt_tokens,
        output_tokens=output_tokens, thinking_tokens=thinking_tokens,
        cost_usd=_cost(name, prompt_tokens, output_tokens, thinking_tokens), prompt_sha256=_sha(prompt),
        prompt_chars=len(prompt), response_sha256=_sha(text) if text else None, response_chars=len(text or ""),
        ok=failure is None and not abandoned and bool(text),
        error=error or (None if text else "réponse vide"),
    )
    return trace, text


CACHE_ENV: Final = "DS3_EXTRACTION_CACHE"
_answers = ExtractionCache()  # réponses Gemini réussies, 5 min, 32 entrées (PR #48)


def call_gemini(prompt: str, schema: type, *, purpose: str, client: Any | None = None,
                model: str | None = None, cache_scope: tuple[str, ...] | None = None) -> str:
    """Appelle Gemini avec la sortie JSON `schema`, trace chaque tentative et renvoie le premier texte JSON reçu.

    Requêtes doublées : sans réponse après `hedge_delay()` secondes, une nouvelle requête part sans couper les
    précédentes (3 au plus, 45 s en tout). Lève GeminiError si aucune ne répond, si l'erreur est définitive ou si la
    réponse est vide. Chaque tentative est tracée, celles abandonnées comprises.

    Cache (PR #48, revue DS5 de la PR #126) : avec `cache_scope` (organisation, utilisateur, rôle, carte, document,
    stockage) et sans client imposé, une réponse réussie est gardée 5 minutes. La clé contient aussi le type de
    document (`purpose`), le modèle, le niveau de réflexion, la température, l'empreinte de la clé d'API et le prompt
    complet. Une réponse servie depuis le cache est tracée (`cached = True`, aucun jeton, coût 0). Les erreurs ne sont
    jamais gardées. `DS3_EXTRACTION_CACHE=0` désactive le cache.
    """
    name = model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
    level = thinking_level()
    temp = temperature()
    if client is None and cache_scope is not None and os.getenv(CACHE_ENV, "1") != "0":
        key = _sha(json.dumps([list(cache_scope), purpose, name, level, temp,
                               _sha(os.getenv("GEMINI_API_KEY", "")), prompt], ensure_ascii=False))
        computed = False

        def compute() -> str:
            nonlocal computed
            computed = True
            return _call_gemini(prompt, schema, purpose, default_client(), name, level, temp)

        started = time.perf_counter()
        text: str = _answers.get_or_compute(key, compute)
        if not computed:
            _record(_cached_trace(prompt, purpose, name, level, temp, text, started), prompt, text)
        return text
    return _call_gemini(prompt, schema, purpose, client or default_client(), name, level, temp)


def _cached_trace(prompt: str, purpose: str, name: str, level: str, temp: float, text: str,
                  started: float) -> CallTrace:
    return CallTrace(
        at=datetime.now(timezone.utc).isoformat(timespec="seconds"), purpose=purpose, model_requested=name,
        model_version=None, thinking_level=level, temperature=temp, attempt=0, abandoned=False,
        latency_ms=int((time.perf_counter() - started) * 1000), prompt_tokens=None, output_tokens=None,
        thinking_tokens=None, cost_usd=0.0, prompt_sha256=_sha(prompt), prompt_chars=len(prompt),
        response_sha256=_sha(text), response_chars=len(text), ok=True, cached=True,
    )


def _call_gemini(prompt: str, schema: type, purpose: str, client: Any, name: str, level: str, temp: float) -> str:
    delay = hedge_delay()
    begin = time.perf_counter()
    pool = ThreadPoolExecutor(max_workers=MAX_ATTEMPTS, thread_name_prefix="ds3-gemini")
    attempts: list[_Attempt] = []
    pending: set[Future[Any]] = set()
    last_error: str | None = None

    def launch() -> None:
        remaining = max(DEADLINE_S - (time.perf_counter() - begin), 1.0)
        config: dict[str, Any] = {
            "temperature": temp,
            "response_mime_type": "application/json",
            "response_schema": schema,
            "thinking_config": {"thinking_level": level},
            "http_options": {"timeout": int(remaining * 1000)},  # millisecondes
        }
        future = pool.submit(client.models.generate_content, model=name, contents=prompt, config=config)
        attempts.append(_Attempt(len(attempts) + 1, time.perf_counter(), future))
        pending.add(future)

    try:
        launch()
        while pending:
            elapsed = time.perf_counter() - begin
            next_launch = len(attempts) * delay if len(attempts) < MAX_ATTEMPTS else DEADLINE_S
            wait_for = max(min(next_launch, DEADLINE_S) - elapsed, 0.0)
            done, _ = wait(pending, timeout=wait_for, return_when=FIRST_COMPLETED)
            # Toutes les tentatives terminées sont tracées avec leur vrai résultat avant de choisir (revue de la
            # PR #126 : deux réponses presque simultanées ne sont jamais notées « abandonnée »). La première, par
            # numéro de tentative, est gardée.
            winner: str | None = None
            fatal: str | None = None
            retries = 0
            for attempt in sorted((a for a in attempts if a.future in done), key=lambda a: a.number):
                pending.discard(attempt.future)
                failure = attempt.future.exception()
                response = None if failure is not None else attempt.future.result()
                trace, text = _trace(prompt, purpose, name, level, temp, attempt, response, failure)
                _record(trace, prompt, text, str(failure) if failure is not None else None)
                if failure is None and text:
                    winner = winner or text
                    continue
                last_error = trace.error
                if failure is not None and not _retryable(failure):
                    fatal = fatal or trace.error
                else:
                    retries += 1
            if winner is not None:
                for other in attempts:
                    if other.future in pending:
                        abandoned, _ = _trace(prompt, purpose, name, level, temp, other, None, None, abandoned=True)
                        _record(abandoned, prompt, None)
                return winner
            if fatal is not None:
                raise GeminiError(f"Appel à Gemini impossible : {fatal}")
            for _ in range(retries):
                if len(attempts) < MAX_ATTEMPTS:
                    launch()  # erreur passagère ou réponse vide : la requête suivante part tout de suite
            if not done:
                if time.perf_counter() - begin >= DEADLINE_S:
                    break
                if len(attempts) < MAX_ATTEMPTS:
                    log.warning("Gemini : pas de réponse après %.0f s, requête doublée.", time.perf_counter() - begin)
                    launch()
        for attempt in attempts:
            if attempt.future in pending:
                abandoned, _ = _trace(prompt, purpose, name, level, temp, attempt, None, None, abandoned=True)
                _record(abandoned, prompt, None)
        if last_error == "réponse vide":
            raise GeminiError("Réponse vide de Gemini.")
        raise GeminiError(f"Appel à Gemini impossible : {last_error or f'aucune réponse en {DEADLINE_S:.0f} s'}")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
