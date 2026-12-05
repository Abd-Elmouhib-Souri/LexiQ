r"""Évalue l'extracteur DS3 (avec le vrai Gemini) sur un jeu de référence.

Lancer depuis la racine du dépôt (la clé GEMINI_API_KEY doit être dans le fichier .env) :
    python -m src.document_intelligence.evaluation.run_gemini_eval
    python -m src.document_intelligence.evaluation.run_gemini_eval --cases DS3-01 DS3-04
    python -m src.document_intelligence.evaluation.run_gemini_eval --reels Z:\ds3_documents_reels
    python -m src.document_intelligence.evaluation.run_gemini_eval --contrats
    python -m src.document_intelligence.evaluation.run_gemini_eval --factures
    python -m src.document_intelligence.evaluation.run_gemini_eval --tableurs
    python -m src.document_intelligence.evaluation.run_gemini_eval --grilles
    python -m src.document_intelligence.evaluation.run_gemini_eval --thinking medium --pause 8   (réglages, D115)
    python -m src.document_intelligence.evaluation.run_gemini_eval --rescore evaluation\results\gemini_….json

Par défaut : documents fictifs du dépôt. Avec --reels : fiches réelles PSEUDONYMISÉES, rangées hors
du dépôt, et ds3_golden_reels.v0.json. Ne jamais envoyer à Gemini un document non pseudonymisé, ni un
document Tradrly sans l'accord de l'encadrant (NDA).

Pour chaque champ, le résultat est classé ainsi :
- correct   : la valeur obtenue est la valeur attendue (ou null attendu et null obtenu) ;
- faux      : une valeur est obtenue, mais pas la bonne ;
- silence   : null obtenu alors qu'une valeur était attendue (prudent, mais à améliorer) ;
- invention : une valeur obtenue alors que null était attendu (le plus grave : « citation ou silence »).
Les champs listés dans attendu.ignorer (document ambigu) ne sont pas notés.
Les réponses complètes sont enregistrées dans evaluation/results/ (ignoré par Git : elles citent le texte des
documents). Un bilan publiable est écrit dans evaluation/bilans/ (versionné) : date, jeu de référence et son
empreinte, modèle, commit, et pour chaque cas son statut et le résultat de chaque champ, sans aucune valeur ni
citation. --rescore refait ce bilan à partir de réponses déjà enregistrées, sans appeler Gemini.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Final, Literal

from src.document_intelligence.contract.v2.models import DS3Request
from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR, GOLDEN_DIR, GOLDEN_FILE, NEEDS_OCR
from src.document_intelligence.extraction.assemble import PROFILES
from src.document_intelligence.extraction.gemini_call import (
    DEFAULT_MODEL,
    TEMPERATURE_ENV,
    THINKING_ENV,
    THINKING_LEVELS,
    collect_traces,
)
from src.document_intelligence.extraction.verify import canon

Outcome = Literal["correct", "faux", "silence", "invention"]
RESULTS_DIR = Path(__file__).resolve().parent / "results"
BILANS_DIR = Path(__file__).resolve().parent / "bilans"
REAL_GOLDEN_FILE = GOLDEN_DIR / "ds3_golden_reels.v0.json"
CONTRACTS_GOLDEN_FILE = GOLDEN_DIR / "ds3_golden_contrats.v0.json"  # contrats de travail fictifs (D44)
INVOICES_GOLDEN_FILE = GOLDEN_DIR / "ds3_golden_factures.v0.json"  # factures fictives (D112)
TABLEURS_GOLDEN_FILE = GOLDEN_DIR / "ds3_golden_tableurs.v0.json"  # fiches de paie XLSX et CSV fictives (D113)
GRIDS_GOLDEN_FILE = GOLDEN_DIR / "ds3_golden_grilles.v0.json"  # grilles de salaires fictives (D114)
GRID_META: Final = ("title", "sector_ar", "effective_date", "unit", "legal_basis")


@dataclass
class CaseScore:
    case_id: str
    status_ok: bool  # le statut (ok / refus) et, pour un refus, le code sont ceux attendus
    fields: dict[str, tuple[Outcome, str | None, str | None]] = field(default_factory=dict)

    def count(self) -> Counter[str]:
        return Counter(outcome for outcome, _, _ in self.fields.values())


def _outcome(expected: str | None, got: str | None) -> Outcome:
    if got == expected:
        return "correct"
    if got is None:
        return "silence"
    return "invention" if expected is None else "faux"


def score_grid(case: dict[str, Any], response: dict[str, Any], status_ok: bool) -> CaseScore:
    """Grille de salaires (D114) : titre, secteur, date d'effet, unité, base légale, puis chaque montant
    (« cat2_ech3 »). Un montant rendu pour une case non attendue est une invention."""
    score = CaseScore(case["id"], status_ok)
    expected = case["attendu"].get("grid")
    if expected is None:
        return score  # refus attendu : seul le statut compte
    got = response.get("result") or {}
    for name in GRID_META:
        score.fields[name] = (_outcome(expected[name], got.get(name)), expected[name], got.get(name))
    got_values = {(v["category"], v["grade"]): v["amount"] for v in got.get("values") or []}
    expected_values = {(int(c), g): amount for c, amounts in expected["values"].items()
                       for g, amount in enumerate(amounts, start=1)}
    for key in sorted(set(expected_values) | {k for k, v in got_values.items() if v is not None}):
        want, have = expected_values.get(key), got_values.get(key)
        score.fields[f"cat{key[0]}_ech{key[1]}"] = (_outcome(want, have), want, have)
    return score


def score_case(case: dict[str, Any], response: dict[str, Any]) -> CaseScore:
    """Compare une réponse ds3.v2 aux valeurs attendues d'un cas du jeu de référence."""
    attendu = case["attendu"]
    if attendu["issue"] == "refus":
        status_ok = response["status"] == "refus" and (response.get("refus") or {}).get("code") == attendu["code_v2"]
    else:
        status_ok = response["status"] == "ok"
    if (case.get("requete") or {}).get("operation") == "extract_wage_grid":
        return score_grid(case, response, status_ok)
    expected_fields: dict[str, str | None] = attendu.get("fields", {})
    got_fields = (response.get("result") or {}).get("fields", {})
    score = CaseScore(case["id"], status_ok)
    ignored = set(attendu.get("ignorer", []))
    expected_type = (case.get("requete") or {}).get("expected_type")
    profile_fields = PROFILES.get(expected_type or "fiche_de_paie", PROFILES["fiche_de_paie"]).fields
    for name in profile_fields:
        if name in ignored:
            continue
        expected = expected_fields.get(name)
        got = (got_fields.get(name) or {}).get("value")
        outcome: Outcome
        if got == expected:
            outcome = "correct"
        elif got is None:
            outcome = "silence"
        elif expected is None:
            outcome = "invention"
        else:
            outcome = "faux"
        score.fields[name] = (outcome, expected, got)
    if "pay_lines" in attendu:
        cited = {c.get("citation_id") for c in response.get("citations") or []}
        _score_pay_lines(score, attendu["pay_lines"], (response.get("result") or {}).get("pay_lines") or [], cited)
    return score


def _score_pay_lines(score: CaseScore, expected: list[dict[str, Any]], got: list[dict[str, Any]],
                     cited: set[str | None]) -> None:
    """Revue DS4 de la PR #120 : les primes attendues sont notées comme les champs, sous la clé
    « pay_lines[<libellé>] ». Correcte = même montant (ou null attendu et rendu) ET citée ; montant attendu mais
    rendu null, ou prime absente = silence ; montant rendu alors que null est attendu, ou prime rendue en plus =
    invention ; autre montant, ou prime sans citation = faux. Une citation doit exister dans la réponse (sinon :
    faux). Chaque prime en plus compte pour une invention, même si deux portent le même libellé. Les libellés sont
    comparés sans casse ni espaces. Bilan final du 02/12 : Gemini peut rendre le libellé imprimé en entier (« Prime
    d'ancienneté / منحة الأقدمية », « Heures supplémentaires 25 % ») là où le jeu de référence garde le libellé
    court ; une prime sans libellé identique est donc rapprochée, en second, d'une prime rendue dont le libellé
    commence par le libellé attendu suivi d'un espace (mot entier). Le montant et la citation restent notés pareil."""
    remaining = list(got)
    pairs: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    for line in expected:  # 1er passage : libellé identique
        match = next((g for g in remaining if canon(g.get("label") or "") == canon(line["label"])), None)
        if match is not None:
            remaining.remove(match)
        pairs.append((line, match))
    for index, (line, match) in enumerate(pairs):  # 2e passage : libellé imprimé plus long, même début
        if match is None:
            match = next((g for g in remaining if _label_extends(g.get("label") or "", line["label"])), None)
            if match is not None:
                remaining.remove(match)
                pairs[index] = (line, match)
    for line, match in pairs:
        key = f"pay_lines[{line['label']}]"
        want = line.get("amount")
        if match is None:
            score.fields[key] = ("silence", want, None)
            continue
        have = match.get("amount")
        outcome: Outcome
        if not match.get("citation_id") or match.get("citation_id") not in cited:
            outcome = "faux"  # prime sans citation, ou citation absente de la réponse : pas traçable
        elif have == want:
            outcome = "correct"
        elif have is None:
            outcome = "silence"
        elif want is None:
            outcome = "invention"
        else:
            outcome = "faux"
        score.fields[key] = (outcome, want, have)
    for number, extra in enumerate(remaining, start=1):  # une clé par prime en plus, jamais écrasée
        score.fields[f"pay_lines[+{number}:{extra.get('label')}]"] = ("invention", None, extra.get("amount"))


def _label_extends(printed: str, short: str) -> bool:
    """Le libellé rendu commence-t-il par le libellé attendu, suivi d'un espace (mot entier) ?"""
    printed_words, short_words = " ".join(printed.casefold().split()), " ".join(short.casefold().split())
    return bool(short_words) and printed_words.startswith(short_words + " ")


def _split_totals(scores: list[CaseScore], *, primes: bool) -> dict[str, int]:
    counts: Counter[str] = Counter(outcome for score in scores for name, (outcome, _, _) in score.fields.items()
                                   if name.startswith("pay_lines[") == primes)
    return {outcome: counts[outcome] for outcome in ("correct", "faux", "silence", "invention")}


def _commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=10,
                             cwd=Path(__file__).resolve().parent, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


TARGET_MS: Final = 20_000  # cahier des charges Tradrly : réponse complète en 20 s au plus (P95)


def duration_ms(response: dict[str, Any]) -> int | None:
    """Temps de traitement DS3 enregistré dans la réponse (meta.processing_ms) : lecture, OCR éventuel et Gemini."""
    value = (response.get("meta") or {}).get("processing_ms")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def timing_summary(durations: list[int]) -> dict[str, Any] | None:
    """Médiane, P95 (rang le plus proche) et maximum ; None s'il n'y a aucune durée."""
    if not durations:
        return None
    ordered = sorted(durations)
    n = len(ordered)
    median = ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) // 2
    return {
        "n": n, "mediane_ms": median, "p95_ms": ordered[math.ceil(0.95 * n) - 1], "max_ms": ordered[-1],
        "sous_20_s": f"{sum(d <= TARGET_MS for d in ordered)}/{n}",
        "methode": "temps du service DS3 seul (meta.processing_ms), hors DS1 et réseau ; P95 au rang le plus proche",
    }


def gemini_summary(calls: dict[str, list[dict[str, Any]]]) -> dict[str, Any] | None:
    """Résumé des appels à Gemini d'une évaluation (D115) : modèles, réglages, jetons, coût, latence. Aucun texte."""
    flat = [call for case_calls in calls.values() for call in case_calls]
    if not flat:
        return None

    def total(key: str) -> int | None:
        values = [call.get(key) for call in flat]
        return sum(v for v in values if isinstance(v, int)) if any(isinstance(v, int) for v in values) else None

    cached = [call for call in flat if call.get("cached")]
    flat = [call for call in flat if not call.get("cached")]  # vrais appels : temps, jetons et coût
    answered = [call for call in flat if call.get("ok")]
    abandoned = sum(bool(call.get("abandoned")) for call in flat)
    failed = sum(not call.get("ok") and not call.get("abandoned") for call in flat)
    raw_costs = [call.get("cost_usd") for call in answered]
    costs = [c for c in raw_costs if isinstance(c, float | int)]
    cost = round(sum(costs), 6) if answered and len(costs) == len(raw_costs) else None
    documents = len(calls)
    return {
        "modele_demande": sorted({str(call.get("model_requested")) for call in flat}),
        "modele_qui_a_repondu": sorted({str(call.get("model_version")) for call in answered}),
        "niveau_de_reflexion": sorted({str(call.get("thinking_level")) for call in flat}),
        "temperature": sorted({call.get("temperature") for call in flat if call.get("temperature") is not None}),
        "appels": len(flat),
        "appels_en_echec": failed,
        "appels_doubles_abandonnes": abandoned,
        "reponses_du_cache": len(cached),
        "jetons_entree": total("prompt_tokens"),
        "jetons_sortie": total("output_tokens"),
        "jetons_reflexion": total("thinking_tokens"),
        "cout_usd_total": cost,
        # Revue DS5 de la PR #126 : une requête doublée puis abandonnée continue chez Google et reste facturée, sans
        # que l'API en donne les jetons ; une requête en échec peut l'être aussi. Le coût est alors un minimum.
        "cout_est_un_minimum": bool(abandoned or failed),
        "cout_usd_par_document": round(cost / documents, 6) if cost is not None and documents else None,
        "latence_gemini": _call_latency([call["latency_ms"] for call in flat if isinstance(call.get("latency_ms"), int)]),
        "tarif": "tarif payant publié par Google (gemini_call.PRICES_USD_PER_M), réflexion comptée comme la sortie, "
                 "sur les appels qui ont répondu ; une requête abandonnée ou en échec peut aussi être facturée, sans "
                 "que l'API en donne les jetons",
    }


def build_bilan(golden_file: Path, scores: list[CaseScore], statuses: dict[str, str], *, date: str,
                model: str | None, durations: dict[str, int | None] | None = None,
                calls: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """Bilan publiable : verdicts, durées et mesures des appels Gemini, jamais une valeur, une citation, un
    avertissement ni un texte de prompt ou de réponse."""
    totals: Counter[str] = sum((score.count() for score in scores), Counter())
    durations = durations or {}
    calls = calls or {}
    return {
        "evaluation": "run_gemini_eval",
        "date": date,
        "jeu_de_reference": golden_file.name,
        "jeu_de_reference_sha256": hashlib.sha256(golden_file.read_bytes()).hexdigest(),
        "modele": model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL,
        "ocr_dans_le_processus": os.getenv("DS3_OCR_INPROCESS") == "1",
        "commit": _commit(),
        "cas": [{"id": score.case_id, "statut": statuses[score.case_id], "statut_attendu": score.status_ok,
                 "duree_ms": durations.get(score.case_id),
                 "gemini": _case_calls(calls.get(score.case_id, [])),
                 "champs": {name: outcome for name, (outcome, _, _) in score.fields.items()}} for score in scores],
        "statuts_attendus": f"{sum(score.status_ok for score in scores)}/{len(scores)}",
        "totaux": {outcome: totals[outcome] for outcome in ("correct", "faux", "silence", "invention")},
        # Revue DS4 de la PR #120 : les primes (pay_lines) sont notées depuis cette révision ; les bilans plus anciens
        # ne notent que les champs scalaires.
        "totaux_champs": _split_totals(scores, primes=False),
        "totaux_primes": _split_totals(scores, primes=True),
        "primes_notees": True,
        "champs_notes": sum(totals.values()),
        "temps_ds3": timing_summary([d for d in durations.values() if d is not None]),
        "gemini": gemini_summary(calls),
    }


def _call_latency(latencies: list[int]) -> dict[str, Any] | None:
    summary = timing_summary(latencies)
    if summary is not None:
        summary["methode"] = "durée de chaque appel à Gemini (réseau compris), sans la lecture ni la vérification"
    return summary


def _case_calls(calls: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not calls:
        return None
    cached = sum(bool(call.get("cached")) for call in calls)
    calls = [call for call in calls if not call.get("cached")]
    raw_costs = [call.get("cost_usd") for call in calls if call.get("ok")]
    costs = [c for c in raw_costs if isinstance(c, float | int)]
    return {
        "appels": len(calls),
        "reponses_du_cache": cached,
        "appels_doubles_abandonnes": sum(bool(call.get("abandoned")) for call in calls),
        "latence_ms": sum(call.get("latency_ms") or 0 for call in calls),
        "jetons": sum((call.get("prompt_tokens") or 0) + (call.get("output_tokens") or 0)
                      + (call.get("thinking_tokens") or 0) for call in calls),
        "cout_usd": round(sum(costs), 6) if costs and len(costs) == len(raw_costs) else None,
    }


def write_bilan(bilan: dict[str, Any], golden_file: Path, stamp: str) -> Path:
    BILANS_DIR.mkdir(exist_ok=True)
    out = BILANS_DIR / f"bilan_{golden_file.stem}_{stamp}.json"
    out.write_text(json.dumps(bilan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def _print_gemini(summary: dict[str, Any] | None) -> None:
    if not summary:
        return
    cost = summary["cout_usd_total"]
    print(f"Gemini : {', '.join(summary['modele_qui_a_repondu'])} (demandé : {', '.join(summary['modele_demande'])}), "
          f"{summary['appels_en_echec']} en échec, {summary['appels_doubles_abandonnes']} requêtes doublées abandonnées, "
          f"réflexion {', '.join(summary['niveau_de_reflexion'])}, température {summary['temperature']} ; "
          f"{summary['appels']} appels ; jetons entrée {summary['jetons_entree']}, sortie {summary['jetons_sortie']}, "
          f"réflexion {summary['jetons_reflexion']} ; coût {cost if cost is not None else '?'} USD au tarif payant "
          f"({summary['cout_usd_par_document']} par document).")
    _print_timing(summary["latence_gemini"], label="Latence Gemini seule")


def _print_timing(timing: dict[str, Any] | None, label: str = "Temps DS3") -> None:
    if timing:
        print(f"{label} : médiane {timing['mediane_ms'] / 1000:.1f} s, P95 {timing['p95_ms'] / 1000:.1f} s, "
              f"max {timing['max_ms'] / 1000:.1f} s ; {timing['sous_20_s']} réponses en 20 s au plus.")


def rescore(results_file: Path, model: str | None) -> int:
    """Refait le bilan à partir de réponses enregistrées (results/gemini_<jeu>_<AAAAMMJJ_HHMMSS>.json)."""
    match = re.fullmatch(r"gemini_(.+)_(\d{8}_\d{6})", results_file.stem)
    golden_file = GOLDEN_DIR / f"{match.group(1)}.json" if match else None
    if match is None or golden_file is None or not golden_file.is_file():
        print(f"Nom de fichier inattendu : {results_file.name} (attendu : gemini_<jeu>_<AAAAMMJJ_HHMMSS>.json).")
        return 2
    stamp = match.group(2)
    cases = {case["id"]: case for case in json.loads(golden_file.read_text(encoding="utf-8"))["cases"]}
    saved = json.loads(results_file.read_text(encoding="utf-8"))
    scores = [score_case(cases[item["case"]], item["response"]) for item in saved]
    statuses = {item["case"]: item["response"]["status"] for item in saved}
    durations = {item["case"]: duration_ms(item["response"]) for item in saved}
    calls = {item["case"]: item.get("gemini", []) for item in saved}
    date = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"
    bilan = build_bilan(golden_file, scores, statuses, date=date, model=model, durations=durations, calls=calls)
    # Conditions de l'évaluation d'origine inconnues ici : ne pas indiquer celles d'aujourd'hui.
    bilan["commit"] = None
    bilan["ocr_dans_le_processus"] = None
    bilan["modele"] = model  # None si --model n'est pas donné : modèle d'origine inconnu
    bilan["refait_par_rescore"] = True
    out = write_bilan(bilan, golden_file, stamp)
    print(f"Bilan : {bilan['statuts_attendus']} statuts attendus, {bilan['totaux']} sur {bilan['champs_notes']} champs.")
    _print_timing(bilan["temps_ds3"])
    print(f"Écrit dans {out}")
    return 0


def request_for(case: dict[str, Any]) -> DS3Request:
    return DS3Request.model_validate({
        "contract_version": "ds3.v2", "request_id": f"eval-{case['id']}", "lang": case["requete"]["lang"],
        "operation": case["requete"].get("operation", "analyze_document"),
        "context": {"organization_id": "org_eval", "user_id": "eval", "role": "accountant",
                    "card_id": "company_eval", "card_type": "company"},
        "document": {"document_id": case["doc_id"], "card_id": "company_eval",
                     "file_name": case["requete"]["file_name"], "mime_type": "application/pdf",
                     "storage_ref": "local://golden_sets/documents"},
        "options": {"expected_type": case["requete"]["expected_type"]},
    })


def _print_case(score: CaseScore, response: dict[str, Any]) -> None:
    marks = {"correct": "OK ", "faux": "FAUX", "silence": "null", "invention": "INVENTION"}
    print(f"\n=== {score.case_id} : statut {response['status']} ({'attendu' if score.status_ok else 'NON ATTENDU'})")
    for name, (outcome, expected, got) in score.fields.items():
        if outcome != "correct" or expected is not None:
            print(f"  {marks[outcome]:9} {name:24} attendu={expected!r:20} obtenu={got!r}")
    for warning in response.get("warnings", []):
        print(f"  ⚠ {warning}")


def _pause(raw: str) -> float:
    """--pause : nombre de secondes >= 0, vérifié avant tout appel à Gemini (un nombre négatif ferait planter
    time.sleep après le premier appel payé, sans écrire les résultats)."""
    try:
        value = float(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{raw!r} : nombre de secondes attendu") from exc
    if not value >= 0 or value == float("inf"):
        raise argparse.ArgumentTypeError(f"{raw!r} : nombre de secondes positif ou nul attendu")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Évalue l'extracteur DS3 avec Gemini.")
    parser.add_argument("--cases", nargs="*", help="Cas à lancer (par défaut : tous sauf ceux qui attendent l'OCR).")
    parser.add_argument("--model", help="Modèle Gemini (par défaut : GEMINI_MODEL du .env).")
    parser.add_argument("--contrats", action="store_true",
                        help="Contrats de travail fictifs du dépôt : utilise ds3_golden_contrats.v0.json (D44).")
    parser.add_argument("--factures", action="store_true",
                        help="Factures fictives du dépôt : utilise ds3_golden_factures.v0.json (D112).")
    parser.add_argument("--tableurs", action="store_true",
                        help="Fiches de paie XLSX et CSV fictives : utilise ds3_golden_tableurs.v0.json (D113).")
    parser.add_argument("--grilles", action="store_true",
                        help="Grilles de salaires fictives : utilise ds3_golden_grilles.v0.json (D114).")
    parser.add_argument("--reels", type=Path, metavar="DOSSIER",
                        help="Fiches réelles pseudonymisées (hors dépôt) : utilise ds3_golden_reels.v0.json.")
    parser.add_argument("--thinking", choices=THINKING_LEVELS,
                        help="Niveau de réflexion de Gemini 3 (D115) ; par défaut DS3_GEMINI_THINKING, sinon low.")
    parser.add_argument("--pause", type=_pause, default=1.0,
                        help="Secondes d'attente entre deux documents (1 par défaut) : sur le niveau gratuit, une pause "
                        "trop courte dépasse la limite de requêtes par minute et Gemini fait attendre (D115).")
    parser.add_argument("--temperature", type=float,
                        help="Température (D115) ; par défaut DS3_GEMINI_TEMPERATURE, sinon 0.")
    parser.add_argument("--rescore", type=Path, metavar="FICHIER",
                        help="Refait le bilan publiable à partir d'un fichier de results/, sans appeler Gemini.")
    args = parser.parse_args(argv)
    if args.rescore:
        return rescore(args.rescore, args.model)
    if args.thinking:
        os.environ[THINKING_ENV] = args.thinking
    if args.temperature is not None:
        os.environ[TEMPERATURE_ENV] = str(args.temperature)
    golden_file, docs_dir = (REAL_GOLDEN_FILE, args.reels) if args.reels else (GOLDEN_FILE, DOCS_DIR)
    if args.contrats:
        golden_file, docs_dir = CONTRACTS_GOLDEN_FILE, DOCS_DIR
    if args.factures:
        golden_file, docs_dir = INVOICES_GOLDEN_FILE, DOCS_DIR
    if args.tableurs:
        golden_file, docs_dir = TABLEURS_GOLDEN_FILE, DOCS_DIR
    if args.grilles:
        golden_file, docs_dir = GRIDS_GOLDEN_FILE, DOCS_DIR
    if not docs_dir.is_dir():
        print(f"Dossier introuvable : {docs_dir}")
        return 2

    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        print("python-dotenv absent : la clé doit être dans les variables d'environnement.")

    from src.document_intelligence.extraction.pipeline import analyze_payslip_pdf

    golden = json.loads(golden_file.read_text(encoding="utf-8"))
    cases = [c for c in golden["cases"] if (c["id"] in args.cases if args.cases else c["id"] not in NEEDS_OCR)]
    missing = [c["requete"]["file_name"] for c in cases if not (docs_dir / c["requete"]["file_name"]).is_file()]
    if missing:
        print(f"Documents absents de {docs_dir} : {', '.join(missing)}")
        return 2
    totals: Counter[str] = Counter()
    statuses = 0
    saved: list[dict[str, Any]] = []
    scores: list[CaseScore] = []
    for case in cases:
        with collect_traces() as traces:
            response = analyze_payslip_pdf(docs_dir / case["requete"]["file_name"], request_for(case),
                                           model=args.model)
        score = score_case(case, response)
        _print_case(score, response)
        totals += score.count()
        statuses += score.status_ok
        saved.append({"case": case["id"], "response": response, "gemini": [asdict(t) for t in traces]})
        scores.append(score)
        time.sleep(args.pause)  # reste sous la limite de requêtes par minute du niveau gratuit

    n = sum(totals.values())
    print(f"\n=== Bilan sur {len(cases)} cas, {n} champs")
    print(f"  statuts attendus : {statuses}/{len(cases)}")
    for outcome in ("correct", "faux", "silence", "invention"):
        print(f"  {outcome:10} {totals[outcome]:3}  ({100 * totals[outcome] / max(n, 1):.0f} %)")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"gemini_{golden_file.stem}_{stamp}.json"
    out.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nRéponses complètes (non versionnées) : {out}")
    statuses_by_case = {item["case"]: item["response"]["status"] for item in saved}
    durations = {item["case"]: duration_ms(item["response"]) for item in saved}
    calls = {item["case"]: item["gemini"] for item in saved}
    bilan = build_bilan(golden_file, scores, statuses_by_case, date=time.strftime("%Y-%m-%d"), model=args.model,
                        durations=durations, calls=calls)
    _print_timing(bilan["temps_ds3"])
    _print_gemini(bilan["gemini"])
    print(f"Bilan publiable (à commiter) : {write_bilan(bilan, golden_file, stamp)}")
    return 0 if totals["invention"] == 0 and statuses == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
