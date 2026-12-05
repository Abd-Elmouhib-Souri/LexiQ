"""Couche d'appel à Gemini 3 et sa trace (D115) : modèle, réglages, latence, jetons, coût ; jamais le texte par défaut."""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.document_intelligence.evaluation.run_gemini_eval import build_bilan, gemini_summary
from src.document_intelligence.extraction import gemini_call
from src.document_intelligence.extraction.gemini_call import (
    DEFAULT_MODEL,
    GeminiError,
    call_gemini,
    collect_traces,
)

USAGE = SimpleNamespace(prompt_token_count=1000, candidates_token_count=200, thoughts_token_count=300)


class _Client:
    def __init__(self, text: str | None = '{"ok": true}', error: Exception | None = None, usage: Any = USAGE,
                 version: str | None = "gemini-3.5-flash") -> None:
        self.text, self.error, self.usage, self.version = text, error, usage, version
        self.calls: list[dict[str, Any]] = []
        self.models = self

    def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(text=self.text, usage_metadata=self.usage, model_version=self.version)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GEMINI_MODEL", "DS3_GEMINI_THINKING", "DS3_GEMINI_TEMPERATURE", "DS3_GEMINI_RELANCE_S",
                 "DS3_TRACE_DIR", "DS3_TRACE_TEXT", "DS3_PRIX_ENTREE_USD", "DS3_PRIX_SORTIE_USD"):
        monkeypatch.delenv(name, raising=False)


def test_default_model_is_a_pinned_gemini_3_not_an_alias() -> None:
    assert DEFAULT_MODEL == "gemini-3.5-flash" and "latest" not in DEFAULT_MODEL
    client = _Client()
    call_gemini("prompt", dict, purpose="fiche_de_paie", client=client)
    assert client.calls[0]["model"] == "gemini-3.5-flash"


def test_every_call_is_traced_with_tokens_cost_and_model() -> None:
    with collect_traces() as traces:
        assert call_gemini("prompt du document", dict, purpose="facture", client=_Client()) == '{"ok": true}'
    (trace,) = traces
    assert (trace.purpose, trace.model_requested, trace.model_version) == ("facture", DEFAULT_MODEL, DEFAULT_MODEL)
    assert (trace.prompt_tokens, trace.output_tokens, trace.thinking_tokens) == (1000, 200, 300)
    assert trace.cost_usd == pytest.approx((1000 * 1.50 + 500 * 9.00) / 1_000_000)  # réflexion payée comme la sortie
    assert trace.ok and trace.error is None and trace.latency_ms >= 0 and trace.temperature == 0.0
    assert len(trace.prompt_sha256) == 64 and trace.prompt_chars == len("prompt du document")


def test_thinking_level_and_temperature_are_sent_when_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DS3_GEMINI_THINKING", "low")
    monkeypatch.setenv("DS3_GEMINI_TEMPERATURE", "1.0")
    client = _Client()
    with collect_traces() as traces:
        call_gemini("p", dict, purpose="grille_salaires", client=client)
    config = client.calls[0]["config"]
    assert config["thinking_config"] == {"thinking_level": "low"} and config["temperature"] == 1.0
    assert (traces[0].thinking_level, traces[0].temperature) == ("low", 1.0)


def test_default_settings_are_low_thinking_and_temperature_zero() -> None:
    client = _Client()
    call_gemini("p", dict, purpose="fiche_de_paie", client=client)
    config = client.calls[0]["config"]
    assert config["thinking_config"] == {"thinking_level": "low"} and config["temperature"] == 0.0


@pytest.mark.parametrize(("name", "value"), [("DS3_GEMINI_THINKING", "maximal"), ("DS3_GEMINI_TEMPERATURE", "3"),
                                             ("DS3_GEMINI_TEMPERATURE", "chaud")])
def test_wrong_settings_are_refused(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(GeminiError, match=name):
        call_gemini("p", dict, purpose="fiche_de_paie", client=_Client())


def test_failed_and_empty_calls_are_traced_then_raised() -> None:
    with collect_traces() as traces, pytest.raises(GeminiError, match="RuntimeError"):
        call_gemini("p", dict, purpose="facture", client=_Client(error=RuntimeError("quota dépassé")))
    assert [(t.ok, t.error is not None, t.cost_usd is None) for t in traces] == [(False, True, True)]
    with collect_traces() as traces, pytest.raises(GeminiError, match="vide"):
        call_gemini("p", dict, purpose="facture", client=_Client(text=""))  # vide : relancé, 3 fois au plus
    assert [(t.attempt, t.ok) for t in traces] == [(1, False), (2, False), (3, False)]


def test_unknown_model_price_gives_no_cost_unless_given(monkeypatch: pytest.MonkeyPatch) -> None:
    with collect_traces() as traces:
        call_gemini("p", dict, purpose="facture", client=_Client(), model="gemini-autre")
    assert traces[0].cost_usd is None
    monkeypatch.setenv("DS3_PRIX_ENTREE_USD", "1")
    monkeypatch.setenv("DS3_PRIX_SORTIE_USD", "2")
    with collect_traces() as traces:
        call_gemini("p", dict, purpose="facture", client=_Client(), model="gemini-autre")
    assert traces[0].cost_usd == pytest.approx((1000 * 1 + 500 * 2) / 1_000_000)


def test_missing_usage_metadata_is_not_an_error() -> None:
    with collect_traces() as traces:
        call_gemini("p", dict, purpose="facture", client=_Client(usage=None, version=None))
    assert (traces[0].prompt_tokens, traces[0].cost_usd, traces[0].model_version, traces[0].ok) == (None, None, None, True)


def test_trace_file_never_holds_document_text_unless_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DS3_TRACE_DIR", str(tmp_path))
    call_gemini("Salaire de base 641,013", dict, purpose="fiche_de_paie", client=_Client())
    (file,) = tmp_path.glob("ds3_gemini_*.jsonl")
    entry = json.loads(file.read_text(encoding="utf-8").splitlines()[0])
    assert "641,013" not in file.read_text(encoding="utf-8") and "prompt" not in entry
    monkeypatch.setenv("DS3_TRACE_TEXT", "1")
    call_gemini("Salaire de base 641,013", dict, purpose="fiche_de_paie", client=_Client())
    assert json.loads(file.read_text(encoding="utf-8").splitlines()[1])["prompt"] == "Salaire de base 641,013"


def test_unwritable_trace_folder_never_breaks_the_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    blocker = tmp_path / "fichier"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("DS3_TRACE_DIR", str(blocker / "dossier"))
    assert call_gemini("p", dict, purpose="facture", client=_Client()) == '{"ok": true}'


def test_bilan_summarizes_calls_without_any_text() -> None:
    with collect_traces() as traces:
        call_gemini("texte secret du document", dict, purpose="facture", client=_Client())
        call_gemini("texte secret du document", dict, purpose="facture", client=_Client())
    from dataclasses import asdict

    calls = {"DS3-F01": [asdict(traces[0])], "DS3-F02": [asdict(traces[1])]}
    summary = gemini_summary(calls)
    assert summary is not None and summary["appels"] == 2 and summary["jetons_reflexion"] == 600
    assert summary["modele_qui_a_repondu"] == ["gemini-3.5-flash"]
    assert summary["cout_usd_par_document"] == pytest.approx(0.006)
    from src.document_intelligence.evaluation.run_gemini_eval import INVOICES_GOLDEN_FILE

    bilan = build_bilan(INVOICES_GOLDEN_FILE, [], {}, date="2026-12-01", model=None, calls=calls)
    assert "secret" not in json.dumps(bilan, ensure_ascii=False) and bilan["gemini"]["appels"] == 2


def test_module_has_a_single_gemini_entry_point() -> None:
    # Les deux appels de DS3 (champs, grilles) passent par call_gemini (cahier des charges §7.1).
    import inspect

    from src.document_intelligence.extraction import gemini, grid

    for module in (gemini, grid):
        assert "generate_content" not in inspect.getsource(module)
    assert "generate_content" in inspect.getsource(gemini_call)


# ------------------------------------------------------------ appel bloqué : requête doublée après 8 s


class ReadTimeout(Exception):  # même nom que l'erreur de délai de httpx, utilisée par le SDK
    pass


class _ApiError(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"HTTP {code}")
        self.code = code


class _Sequence(_Client):
    """Faux client : chaque appel suit le comportement donné (erreur, attente en secondes, ou réponse)."""

    def __init__(self, *behaviours: Exception | float | None) -> None:
        super().__init__()
        self.behaviours = list(behaviours)

    def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        behaviour = self.behaviours.pop(0) if self.behaviours else None
        if isinstance(behaviour, Exception):
            raise behaviour
        if isinstance(behaviour, float):
            time.sleep(behaviour)
        return SimpleNamespace(text=self.text, usage_metadata=self.usage, model_version=self.version)


@pytest.fixture
def _fast_hedge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DS3_GEMINI_RELANCE_S", "0.05")


@pytest.mark.parametrize("first_error", [ReadTimeout("lecture trop longue"), _ApiError(503), _ApiError(429)])
def test_transient_error_launches_the_next_request_at_once(first_error: Exception) -> None:
    client = _Sequence(first_error)
    with collect_traces() as traces:
        assert call_gemini("p", dict, purpose="facture", client=client) == '{"ok": true}'
    assert [(t.attempt, t.ok) for t in traces] == [(1, False), (2, True)]
    assert client.calls[0]["config"]["http_options"]["timeout"] <= 45_000


@pytest.mark.usefixtures("_fast_hedge")
def test_stuck_request_is_doubled_and_the_first_answer_wins() -> None:
    client = _Sequence(1.5, None)  # la 1re reste bloquée, la 2e répond tout de suite
    started = time.perf_counter()
    with collect_traces() as traces:
        assert call_gemini("p", dict, purpose="facture", client=client) == '{"ok": true}'
    assert time.perf_counter() - started < 1.0  # sans attendre la requête bloquée
    assert sorted((t.attempt, t.ok, t.abandoned) for t in traces) == [(1, False, True), (2, True, False)]


@pytest.mark.usefixtures("_fast_hedge")
def test_two_stuck_requests_give_a_third() -> None:
    client = _Sequence(1.5, 1.5, None)
    with collect_traces() as traces:
        assert call_gemini("p", dict, purpose="facture", client=client) == '{"ok": true}'
    assert len(client.calls) == 3
    assert [t.attempt for t in traces if t.ok] == [3] and sum(t.abandoned for t in traces) == 2


def test_three_failures_are_an_error() -> None:
    with collect_traces() as traces, pytest.raises(GeminiError, match="503"):
        call_gemini("p", dict, purpose="facture", client=_Sequence(_ApiError(503), _ApiError(503), _ApiError(503)))
    assert [t.attempt for t in traces] == [1, 2, 3]


def test_definitive_error_is_not_retried() -> None:
    client = _Sequence(_ApiError(400))
    with pytest.raises(GeminiError, match="code 400"):
        call_gemini("p", dict, purpose="facture", client=client)
    assert len(client.calls) == 1


def test_hedge_delay_can_be_changed_but_not_to_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DS3_GEMINI_RELANCE_S", "0")
    with pytest.raises(GeminiError, match="DS3_GEMINI_RELANCE_S"):
        call_gemini("p", dict, purpose="facture", client=_Client())


def test_summary_counts_failed_and_abandoned_calls_apart() -> None:
    from dataclasses import asdict

    with collect_traces() as traces:
        call_gemini("p", dict, purpose="facture", client=_Sequence(_ApiError(503)))
    summary = gemini_summary({"DS3-F01": [asdict(t) for t in traces]})
    assert summary is not None
    assert (summary["appels"], summary["appels_en_echec"], summary["modele_qui_a_repondu"]) == (
        2, 1, ["gemini-3.5-flash"])
    assert summary["cout_usd_total"] == pytest.approx((1000 * 1.50 + 500 * 9.00) / 1_000_000)  # appel qui a répondu


@pytest.mark.parametrize(("printed", "name"), [
    ("Mme Leila Hamdi", "Leila Hamdi"), ("M. Ahmed Ben Salah", "Ahmed Ben Salah"), ("Mlle  Nour Ayari", "Nour Ayari"),
    ("السيدة هالة المرزوقي", "هالة المرزوقي"), ("Ahmed Ben Salah", "Ahmed Ben Salah"), ("Mohamed Mrad", "Mohamed Mrad"),
    # revue DS5 de la PR #126 : civilité seule -> None (comme annoncé) ; plusieurs personnes -> texte imprimé tel quel
    ("Madame", None), ("Mme", None), ("السيدة", None), ("Mr. et Mme Hamdi", "Mr. et Mme Hamdi"),
    ("M. & Mme Hamdi", "M. & Mme Hamdi"), ("السيد و السيدة الهمامي", "السيد و السيدة الهمامي"),
    ("Mme Mmes Hamdi", "Mmes Hamdi"), ("Mmeur Ali", "Mmeur Ali"),
])
def test_civility_is_not_part_of_a_person_name(printed: str, name: str | None) -> None:
    from src.document_intelligence.extraction.normalize import normalize_person_name

    assert normalize_person_name(printed) == name


# ------------------------------------------------------------ revue DS1 et revue automatique de la PR #126

SECRET = "Salaire fictif 641,013; nom fictif Ahmed"


def test_error_message_is_never_stored_in_the_trace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reproduction d'Achref : un message d'erreur qui reprend du texte du document n'apparaît ni dans la trace, ni
    dans le JSONL, ni dans l'erreur levée, sans DS3_TRACE_TEXT."""
    monkeypatch.setenv("DS3_TRACE_DIR", str(tmp_path))
    with collect_traces() as traces, pytest.raises(GeminiError) as raised:
        call_gemini("p", dict, purpose="facture", client=_Client(error=RuntimeError(SECRET)))
    assert traces[0].error == "RuntimeError"
    assert "641" not in str(raised.value) and "Ahmed" not in str(raised.value)
    written = "".join(f.read_text(encoding="utf-8") for f in tmp_path.glob("*.jsonl"))
    assert written and "641" not in written and "Ahmed" not in written and "error_detail" not in written


def test_error_message_is_kept_only_for_explicit_local_diagnosis(tmp_path: Path,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DS3_TRACE_DIR", str(tmp_path))
    monkeypatch.setenv("DS3_TRACE_TEXT", "1")
    with pytest.raises(GeminiError):
        call_gemini("p", dict, purpose="facture", client=_Client(error=RuntimeError(SECRET)))
    (line,) = "".join(f.read_text(encoding="utf-8") for f in tmp_path.glob("*.jsonl")).splitlines()
    entry = json.loads(line)
    assert entry["error"] == "RuntimeError" and entry["error_detail"] == SECRET


def test_http_code_is_kept_as_a_safe_category() -> None:
    with collect_traces() as traces, pytest.raises(GeminiError, match=r"_ApiError \(code 400\)"):
        call_gemini("p", dict, purpose="facture", client=_Sequence(_ApiError(400)))
    assert traces[0].error == "_ApiError (code 400)"


def test_two_simultaneous_collections_never_mix_their_traces() -> None:
    """Reproduction d'Achref : deux fils, deux collectes ouvertes en même temps (DOSSIER_A, DOSSIER_B)."""
    import threading

    barrier = threading.Barrier(2)
    results: dict[str, list[str]] = {}

    def run(name: str) -> None:
        with collect_traces() as traces:
            barrier.wait()
            call_gemini(f"prompt {name}", dict, purpose=name, client=_Client())
            barrier.wait()  # les deux appels sont faits pendant que les deux collectes sont ouvertes
        results[name] = [t.purpose for t in traces]

    threads = [threading.Thread(target=run, args=(name,)) for name in ("DOSSIER_A", "DOSSIER_B")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert results == {"DOSSIER_A": ["DOSSIER_A"], "DOSSIER_B": ["DOSSIER_B"]}


def test_nested_collection_still_sees_the_inner_calls() -> None:
    with collect_traces() as outer:
        call_gemini("p", dict, purpose="facture", client=_Client())
        with collect_traces() as inner:
            call_gemini("p", dict, purpose="grille_salaires", client=_Client())
    assert [t.purpose for t in inner] == ["grille_salaires"]
    assert [t.purpose for t in outer] == ["facture", "grille_salaires"]


def test_simultaneous_replies_are_both_traced_as_answered(monkeypatch: pytest.MonkeyPatch) -> None:
    """Revue automatique : deux tentatives terminées dans le même tour ne sont jamais notées « abandonnée »."""
    from concurrent.futures import Future

    first: Future[Any] = Future()
    second: Future[Any] = Future()
    reply = SimpleNamespace(text='{"ok": true}', usage_metadata=USAGE, model_version="gemini-3.5-flash")
    futures = iter([first, second])

    class _Pool:
        def __init__(self, *args: Any, **kwargs: Any) -> None: ...

        def submit(self, *args: Any, **kwargs: Any) -> Future[Any]:
            return next(futures)

        def shutdown(self, *args: Any, **kwargs: Any) -> None: ...

    calls = {"n": 0}

    def fake_wait(pending: set[Future[Any]], timeout: float, return_when: str) -> tuple[set[Any], set[Any]]:
        calls["n"] += 1
        if calls["n"] == 1:
            return set(), set(pending)  # pas de réponse avant le délai : 2e requête
        first.set_result(reply)
        second.set_result(reply)
        return {first, second}, set()

    monkeypatch.setattr(gemini_call, "ThreadPoolExecutor", _Pool)
    monkeypatch.setattr(gemini_call, "wait", fake_wait)
    with collect_traces() as traces:
        assert call_gemini("p", dict, purpose="facture", client=_Client()) == '{"ok": true}'
    assert [(t.attempt, t.ok, t.abandoned) for t in traces] == [(1, True, False), (2, True, False)]


@pytest.mark.parametrize("pause", ["-1", "nan", "inf", "abc"])
def test_invalid_pause_is_refused_before_any_gemini_call(pause: str) -> None:
    from src.document_intelligence.evaluation.run_gemini_eval import main

    with pytest.raises(SystemExit) as stopped:
        main(["--pause", pause])
    assert stopped.value.code == 2  # argparse refuse avant tout appel
