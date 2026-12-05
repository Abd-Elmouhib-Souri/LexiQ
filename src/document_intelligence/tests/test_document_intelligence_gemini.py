"""Tests de l'appel à Gemini, de la chaîne complète et du score, avec un faux client Gemini.

Aucun appel réseau, aucune clé : le faux client renvoie un JSON préparé à l'avance.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.document_intelligence.contract.v2.models import DS3Response
from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR
from src.document_intelligence.evaluation.run_gemini_eval import request_for, score_case
from src.document_intelligence.extraction.assemble import PAYSLIP_FIELDS, GeminiPayslipAnswer
from src.document_intelligence.extraction.gemini import (
    GeminiError,
    GeminiPayslipOutput,
    ask_gemini,
    build_prompt,
)
from src.document_intelligence.extraction.pipeline import analyze_payslip_pdf
from src.document_intelligence.reading.pdf_natif import read_pdf
from src.document_intelligence.tests.test_document_intelligence_golden import (
    CASES,
    NEEDS_OCR,
    _perfect_gemini,
)


class FakeClient:
    """Imite google.genai.Client : client.models.generate_content(...) renvoie un objet avec .text."""

    def __init__(self, text: str | None = None, error: Exception | None = None) -> None:
        self.text, self.error = text, error
        self.calls: list[dict[str, Any]] = []
        self.models = self

    def generate_content(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(text=self.text)


def _output_json(answer: GeminiPayslipAnswer) -> str:
    """Ce que Gemini renverrait pour cette réponse (format GeminiPayslipOutput)."""
    data: dict[str, Any] = {"document_type": answer.document_type}
    for name in PAYSLIP_FIELDS:
        found = answer.fields.get(name)
        data[name] = found.model_dump() if found else {"raw": None, "line_id": None}
    data["pay_lines"] = [line.model_dump() for line in answer.pay_lines]
    GeminiPayslipOutput.model_validate(data)
    return json.dumps(data, ensure_ascii=False)


def _perfect_client(case_id: str) -> FakeClient:
    case = CASES[case_id]
    doc = read_pdf(DOCS_DIR / case["requete"]["file_name"], document_id=case["doc_id"])
    return FakeClient(_output_json(_perfect_gemini(case, doc)))


def _run(case_id: str, client: FakeClient) -> dict[str, Any]:
    case = CASES[case_id]
    return analyze_payslip_pdf(DOCS_DIR / case["requete"]["file_name"], request_for(case), client=client)


# ------------------------------------------------------------ prompt et appel


def test_prompt_contains_rules_fields_and_numbered_lines() -> None:
    doc = read_pdf(DOCS_DIR / "paie_fictive_01_fr.pdf")
    prompt = build_prompt(doc)
    assert "Ne devine jamais" in prompt
    assert all(f"- {name} :" in prompt for name in PAYSLIP_FIELDS)
    assert "[p1_l8] Salaire de base  641,013" in prompt


def test_call_uses_json_output_and_zero_temperature() -> None:
    client = _perfect_client("DS3-01")
    ask_gemini(read_pdf(DOCS_DIR / "paie_fictive_01_fr.pdf"), client=client, model="modele-test")
    call = client.calls[0]
    assert call["model"] == "modele-test"
    assert call["config"]["temperature"] == 0.0
    assert call["config"]["response_mime_type"] == "application/json"
    assert call["config"]["response_schema"] is GeminiPayslipOutput


@pytest.mark.parametrize("text", [None, "", "pas du json", '{"document_type": "fiche_de_paie"}'])
def test_unusable_answer_raises_gemini_error(text: str | None) -> None:
    with pytest.raises(GeminiError):
        ask_gemini(read_pdf(DOCS_DIR / "paie_fictive_01_fr.pdf"), client=FakeClient(text))


# ------------------------------------------------------------ chaîne complète


@pytest.mark.parametrize("case_id", sorted(set(CASES) - NEEDS_OCR))
def test_perfect_gemini_scores_100_percent(case_id: str) -> None:
    response = _run(case_id, _perfect_client(case_id))
    DS3Response.model_validate(response)
    score = score_case(CASES[case_id], response)
    assert score.status_ok
    # champs + primes attendues (revue DS4 de la PR #120 : les primes sont notées)
    assert score.count() == {"correct": len(PAYSLIP_FIELDS) + len(CASES[case_id]["attendu"].get("pay_lines", []))}


def test_scanned_page_is_not_sent_to_gemini() -> None:
    client = FakeClient("{}")
    response = _run("DS3-03", client)
    assert client.calls == []  # rien à lire : pas d'appel (ni de coût) inutile
    assert response["status"] == "refus" and response["refus"]["code"] == "SOURCE_MANQUANTE"
    assert any("OCR" in w for w in response["warnings"])


def test_gemini_failure_gives_a_retryable_error_without_details() -> None:
    response = _run("DS3-01", FakeClient(error=RuntimeError("quota dépassé pour la clé xyz")))
    DS3Response.model_validate(response)
    assert response["status"] == "erreur" and response["retryable"] is True
    assert "xyz" not in json.dumps(response)  # aucun détail technique renvoyé à DS1


def test_corrupted_file_is_refused(tmp_path: Any) -> None:
    broken = tmp_path / "casse.pdf"
    broken.write_bytes(b"ceci n'est pas un pdf")
    case = CASES["DS3-01"]
    response = analyze_payslip_pdf(broken, request_for(case), client=FakeClient("{}"))
    assert response["status"] == "refus" and response["ds3_code"] == "FILE_EMPTY_OR_CORRUPTED"


# ------------------------------------------------------------ score


def test_score_detects_an_invention_and_a_wrong_value() -> None:
    case = CASES["DS3-04"]
    answer = _perfect_gemini(case, read_pdf(DOCS_DIR / case["requete"]["file_name"]))
    response = _run("DS3-04", FakeClient(_output_json(answer)))
    # On abîme la réponse comme le ferait un mauvais modèle :
    fields = response["result"]["fields"]
    fields["employment_status"]["value"] = "temporaire"  # « CDD » interprété : invention
    fields["grade"]["value"] = "1"  # mauvaise valeur
    fields["base_salary"]["value"] = None  # valeur ratée : silence
    outcomes = {name: o for name, (o, _, _) in score_case(case, response).fields.items()}
    assert outcomes["employment_status"] == "invention"
    assert outcomes["grade"] == "faux"
    assert outcomes["base_salary"] == "silence"


# ------------------------------------------------------------ jeu de référence des fiches réelles

REAL_GOLDEN = Path(__file__).resolve().parents[1] / "evaluation" / "golden_sets"


def test_real_golden_set_is_consistent() -> None:
    from src.document_intelligence.evaluation import check_golden

    assert check_golden.main([
        "--golden", str(REAL_GOLDEN / "ds3_golden_reels.v0.json"),
        "--sources", str(REAL_GOLDEN / "sources_documents_reels.csv"),
    ]) == 0


def test_ignored_fields_are_not_scored() -> None:
    case = {"id": "X", "attendu": {"issue": "ok", "fields": {"gross_salary": "1.000"}, "ignorer": ["base_salary"]}}
    response = {"status": "ok", "result": {"fields": {"gross_salary": {"value": "1.000"},
                                                       "base_salary": {"value": "999.000"}}}}
    score = score_case(case, response)
    assert "base_salary" not in score.fields
    assert score.count()["invention"] == 0


def test_missing_real_documents_folder_stops_before_calling_gemini(tmp_path: Any) -> None:
    from src.document_intelligence.evaluation.run_gemini_eval import main

    assert main(["--reels", str(tmp_path / "absent")]) == 2
    assert main(["--reels", str(tmp_path)]) == 2  # dossier vide : documents absents, aucun appel


# ------------------------------------------------------------ bilan publiable


def test_rescore_writes_a_publishable_bilan_without_document_text(tmp_path: Any, monkeypatch: Any) -> None:
    from src.document_intelligence.evaluation import run_gemini_eval

    monkeypatch.setattr(run_gemini_eval, "BILANS_DIR", tmp_path / "bilans")
    case = CASES["DS3-04"]
    answer = _perfect_gemini(case, read_pdf(DOCS_DIR / case["requete"]["file_name"]))
    response = _run("DS3-04", FakeClient(_output_json(answer)))
    response["result"]["fields"]["base_salary"]["value"] = None  # un silence, pour vérifier les totaux
    saved = tmp_path / "gemini_ds3_golden.v0_20261129_185538.json"
    saved.write_text(json.dumps([{"case": "DS3-04", "response": response}], ensure_ascii=False), encoding="utf-8")

    assert run_gemini_eval.main(["--rescore", str(saved)]) == 0

    out = tmp_path / "bilans" / "bilan_ds3_golden.v0_20261129_185538.json"
    bilan = json.loads(out.read_text(encoding="utf-8"))
    assert bilan["date"] == "2026-11-29" and bilan["jeu_de_reference"] == "ds3_golden.v0.json"
    assert bilan["commit"] is None and bilan["ocr_dans_le_processus"] is None  # conditions d'origine inconnues
    assert bilan["refait_par_rescore"] is True
    assert bilan["modele"] is None
    assert bilan["statuts_attendus"] == "1/1"
    assert bilan["totaux_champs"] == {"correct": len(PAYSLIP_FIELDS) - 1, "faux": 0, "silence": 1, "invention": 0}
    assert bilan["totaux_primes"] == {"correct": 1, "faux": 0, "silence": 0, "invention": 0}  # DS3-04 : une prime
    assert bilan["totaux"] == {"correct": len(PAYSLIP_FIELDS), "faux": 0, "silence": 1, "invention": 0}
    assert bilan["primes_notees"] is True
    assert bilan["cas"][0]["champs"]["base_salary"] == "silence"
    assert bilan["cas"][0]["duree_ms"] == response["meta"]["processing_ms"]
    assert bilan["temps_ds3"]["n"] == 1 and bilan["temps_ds3"]["sous_20_s"] in {"0/1", "1/1"}
    text = out.read_text(encoding="utf-8")
    # Aucune valeur, citation ni avertissement du document : seulement des verdicts.
    for leaked in ("Karim", "Haddad", "1275", "CDD", "citation", "warnings", "p1_l"):
        assert leaked not in text


def test_rescore_refuses_an_unexpected_file_name(tmp_path: Any) -> None:
    from src.document_intelligence.evaluation.run_gemini_eval import main

    other = tmp_path / "reponses.json"
    other.write_text("[]", encoding="utf-8")
    assert main(["--rescore", str(other)]) == 2


def test_timing_summary_gives_median_p95_and_share_under_20_s() -> None:
    from src.document_intelligence.evaluation.run_gemini_eval import timing_summary

    assert timing_summary([]) is None
    timing = timing_summary([1_000, 3_000, 2_000, 25_000] + [4_000] * 16)  # 20 durées
    assert timing is not None
    assert timing["n"] == 20 and timing["mediane_ms"] == 4_000 and timing["max_ms"] == 25_000
    assert timing["p95_ms"] == 4_000  # rang 19 sur 20 (rang le plus proche) : la seule réponse lente est au-delà
    assert timing["sous_20_s"] == "19/20"
    assert timing_summary([5_000, 30_000])["p95_ms"] == 30_000  # type: ignore[index]


def test_bonuses_are_scored_missing_wrong_invented_and_untraced() -> None:
    """Revue DS4 de la PR #120 : les primes attendues sont notées (manquante, fausse, inventée, sans citation)."""
    case = CASES["DS3-01"]  # primes attendues : transport 56.000, présence 36.000
    response = _run("DS3-01", _perfect_client("DS3-01"))
    lines = response["result"]["pay_lines"]
    outcomes = {name: o for name, (o, _, _) in score_case(case, response).fields.items() if name.startswith("pay_lines[")}
    assert outcomes == {"pay_lines[Prime de transport]": "correct", "pay_lines[Prime de présence]": "correct"}

    transport, presence = lines
    transport["amount"] = "65.000"  # mauvais montant
    presence["citation_id"] = None  # prime sans citation
    lines.append({"label": "Prime de panier", "amount": "20.000", "citation_id": "p1_l1"})  # prime inventée
    lines.append({"label": "Prime de panier", "amount": "20.000", "citation_id": "p1_l1"})  # même libellé, en double
    outcomes = {name: o for name, (o, _, _) in score_case(case, response).fields.items() if name.startswith("pay_lines[")}
    assert outcomes == {"pay_lines[Prime de transport]": "faux", "pay_lines[Prime de présence]": "faux",
                        "pay_lines[+1:Prime de panier]": "invention", "pay_lines[+2:Prime de panier]": "invention"}

    transport["amount"], presence["citation_id"] = "56.000", "INEXISTANTE"  # citation absente de la réponse
    outcomes = {name: o for name, (o, _, _) in score_case(case, response).fields.items() if name.startswith("pay_lines[")}
    assert outcomes["pay_lines[Prime de transport]"] == "correct"
    assert outcomes["pay_lines[Prime de présence]"] == "faux"

    response["result"]["pay_lines"] = []  # primes oubliées
    outcomes = {name: o for name, (o, _, _) in score_case(case, response).fields.items() if name.startswith("pay_lines[")}
    assert set(outcomes.values()) == {"silence"} and len(outcomes) == 2


def _bonus_outcomes(case: dict[str, Any], response: dict[str, Any]) -> dict[str, str]:
    return {name: o for name, (o, _, _) in score_case(case, response).fields.items() if name.startswith("pay_lines[")}


def test_bonus_printed_with_a_longer_label_is_matched_not_invented() -> None:
    """Bilan final du 02/12 : « Prime de transport / منحة النقل » rendu pour « Prime de transport » attendu n'est ni
    un silence ni une invention ; le montant et la citation restent notés, et un libellé seulement voisin ne suffit
    pas (mot entier)."""
    case = CASES["DS3-01"]  # primes attendues : transport 56.000, présence 36.000
    response = _run("DS3-01", _perfect_client("DS3-01"))
    transport, presence = response["result"]["pay_lines"]
    transport["label"] = "Prime de transport / منحة النقل"
    presence["label"], presence["amount"] = "Prime de présence 2 j", "40.000"
    outcomes = _bonus_outcomes(case, response)
    assert outcomes == {"pay_lines[Prime de transport]": "correct", "pay_lines[Prime de présence]": "faux"}

    transport["label"] = "Prime de transports"  # pas le même mot : prime en plus, l'attendue manque
    outcomes = _bonus_outcomes(case, response)
    assert outcomes["pay_lines[Prime de transport]"] == "silence"
    assert outcomes["pay_lines[+1:Prime de transports]"] == "invention"

    transport["label"] = "Prime de transport"  # le libellé identique passe avant le libellé plus long
    response["result"]["pay_lines"].append({"label": "Prime de transport exceptionnelle", "amount": "10.000",
                                            "citation_id": transport["citation_id"]})
    outcomes = _bonus_outcomes(case, response)
    assert outcomes["pay_lines[Prime de transport]"] == "correct"
    assert outcomes["pay_lines[+1:Prime de transport exceptionnelle]"] == "invention"
