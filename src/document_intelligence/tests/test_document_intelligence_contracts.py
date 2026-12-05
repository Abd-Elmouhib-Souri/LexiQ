"""Contrats de travail (D44) : normalisation du type, jeu de référence fictif et chaîne complète, sans réseau.

La chaîne est testée avec un « Gemini parfait » (il recopie exactement le texte imprimé) : on vérifie ainsi la
lecture, la vérification « citation ou silence », la normalisation et l'assemblage, sans appeler Gemini.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.document_intelligence.contract.v2.models import DS3Request, DS3Response
from src.document_intelligence.evaluation.fictive_contracts import (
    CONTRACTS,
    CONTRACTS_GOLDEN_FILE,
    CONTRACTS_SOURCES_FILE,
    build_contracts_golden,
)
from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR, FICTIVE_MARK
from src.document_intelligence.extraction import pipeline
from src.document_intelligence.extraction.assemble import (
    CONTRACT_FIELDS,
    CONTRACT_PROFILE,
    PAYSLIP_FIELDS,
    GeminiPayslipAnswer,
    build_payslip_response,
)
from src.document_intelligence.extraction.gemini import CONTRACT_FIELD_GUIDE, GeminiContractOutput, build_prompt
from src.document_intelligence.extraction.normalize import normalize_contract_type
from src.document_intelligence.intermediate import IntermediateDocument
from src.document_intelligence.reading.docx_natif import read_docx
from src.document_intelligence.reading.pdf_natif import read_pdf
from src.document_intelligence.tests.test_document_intelligence_golden import (
    _perfect_gemini,
)

GOLDEN: dict[str, Any] = json.loads(CONTRACTS_GOLDEN_FILE.read_text(encoding="utf-8"))
CASES = {case["id"]: case for case in GOLDEN["cases"]}


def _read(path: Any) -> IntermediateDocument:
    """PDF ou DOCX (D45), comme la chaîne."""
    return read_docx(path) if path.suffix == ".docx" else read_pdf(path)


# ------------------------------------------------------------ type de contrat


@pytest.mark.parametrize(("printed", "expected"), [
    ("CDI", "CDI"),
    ("Contrat à durée indéterminée", "CDI"),
    ("contrat de travail à durée INDÉTERMINÉE", "CDI"),
    ("عقد شغل لمدة غير معينة", "CDI"),
    ("غير محدد المدة", "CDI"),
    ("CDD", "CDD"),
    ("Contrat à durée déterminée (CDD)", "CDD"),
    ("عقد شغل لمدة معينة", "CDD"),
    ("محدد المدة", "CDD"),
    # Rien de reconnaissable, ou les deux à la fois : null (valeur_incoherente), jamais deviné.
    ("Contrat de travail", None),
    ("Permanent", None),
    ("CDI / CDD", None),
    ("Date de fin : 31/07/2026", None),  # une date de fin ne fait jamais un CDD
    ("Durée à déterminer", None),  # revue DS1 (PR #120) : le verbe « déterminer » ne déclare pas un CDD
    ("Durée à déterminer ultérieurement", None),
    ("CDI à déterminer", "CDI"),
])
def test_contract_type_is_read_only_from_its_printed_label(printed: str, expected: str | None) -> None:
    assert normalize_contract_type(printed) == expected


# ------------------------------------------------------------ jeu de référence


def test_contracts_golden_file_is_up_to_date() -> None:
    assert GOLDEN == json.loads(json.dumps(build_contracts_golden(), ensure_ascii=False)), (
        "Relancer : python -m src.document_intelligence.evaluation.fictive_contracts"
    )


def test_every_contract_is_registered_fictive_and_native() -> None:
    registered = CONTRACTS_SOURCES_FILE.read_text(encoding="utf-8")
    for spec in CONTRACTS:
        assert spec.file_name in registered
        doc = _read(DOCS_DIR / spec.file_name)
        lines = [line.text for page in doc.pages for line in page.lines]
        assert FICTIVE_MARK in lines[:2]  # DOCX : l'en-tête vient avant
        assert not any(page.pending_zones for page in doc.pages)  # natif : aucune zone pour l'OCR
        assert spec.file_name.endswith(".docx") == (spec.docx is not None)
        assert set(spec.fields) <= set(CONTRACT_FIELDS)


def test_docx_contract_reads_header_table_and_page_two_but_not_the_deleted_salary() -> None:
    doc = _read(DOCS_DIR / CASES["DS3-C08"]["requete"]["file_name"])
    text = doc.full_text()
    assert doc.reader.startswith("docx_natif") and doc.page_count == 2
    assert "[p1_l1] Employeur : Carthage Emballages SA (fictive)" in text  # en-tête
    assert "Salaire de base  590,450 dinars par mois" in text  # une rangée de tableau = une ligne
    assert "600,000" not in text  # supprimé en suivi des modifications
    assert "[p2_l2] Fait à Sfax, le 25/03/2026" in text  # après le saut de page
    assert all(line.bbox is None for page in doc.pages for line in page.lines)


def test_ghofrane_test_cases_are_all_present() -> None:
    by_note = " ".join(case["note"] for case in GOLDEN["cases"])
    assert {case["attendu"]["fields"].get("contract_type") for case in GOLDEN["cases"]} >= {"CDI", "CDD", None}
    assert "contract_type" not in CASES["DS3-C03"]["attendu"]["fields"]  # type absent malgré une date de fin
    assert CASES["DS3-C03"]["attendu"]["fields"]["end_date"] == "2026-09-14"
    assert "base_salary" not in CASES["DS3-C06"]["attendu"]["fields"]  # citation manquante
    assert "contradiction" in by_note.lower() and "divergence" in by_note.lower()


# ------------------------------------------------------------ chaîne complète avec un « Gemini parfait »


def _request(case: dict[str, Any], expected_type: str | None = "contrat_travail") -> DS3Request:
    return DS3Request.model_validate({
        "contract_version": "ds3.v2", "request_id": f"req-{case['id']}", "lang": case["requete"]["lang"],
        "operation": "analyze_document",
        "context": {"organization_id": "org_demo", "user_id": "u1", "role": "lawyer",
                    "card_id": "case_042", "card_type": "case"},
        "document": {"document_id": case["doc_id"], "card_id": "case_042",
                     "file_name": case["requete"]["file_name"], "mime_type": "application/pdf",
                     "storage_ref": "tradrly://cards/case_042/documents/" + case["doc_id"]},
        "options": {"expected_type": expected_type},
    })


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_contract_pipeline_gives_the_expected_answer(case_id: str) -> None:
    case = CASES[case_id]
    doc = _read(DOCS_DIR / case["requete"]["file_name"])
    response = build_payslip_response(_request(case), doc, _perfect_gemini(case, doc), profile=CONTRACT_PROFILE)
    DS3Response.model_validate(response)
    assert response["status"] == "ok"
    result = response["result"]
    assert result["document_type"] == "contrat_travail"
    attendu = case["attendu"]
    assert set(result["fields"]) == set(CONTRACT_FIELDS)
    for name in CONTRACT_FIELDS:
        got = result["fields"][name]
        expected = attendu["fields"].get(name)
        assert got["value"] == expected, name
        if name in attendu.get("unreadable", {}):  # imprimé mais non renvoyé (ex. montant sans devise) : cité
            assert got["citation_id"] and got["unreadable_reason"] == attendu["unreadable"][name], name
        elif expected is None:
            assert got["citation_id"] is None and got["unreadable_reason"] == "absent_du_document", name
        else:
            assert got["citation_id"] and got["unreadable_reason"] is None, name  # chaque valeur est citée
    assert [(p["label"], p["amount"]) for p in result["pay_lines"]] == [
        (p["label"], p["amount"]) for p in attendu["pay_lines"]]
    assert all(p["citation_id"] for p in result["pay_lines"])
    assert result["complete"] is (attendu["issue"] == "ok")
    assert result["summary"].startswith("Contrat de travail" if case["requete"]["lang"] == "fr" else "عقد شغل")


def test_salary_is_never_taken_from_a_line_without_an_amount() -> None:
    # Un Gemini fautif cite la ligne « selon la grille » pour le salaire : la vérification le rejette.
    case = CASES["DS3-C06"]
    doc = _read(DOCS_DIR / case["requete"]["file_name"])
    answer = _perfect_gemini(case, doc)
    grid_line = next(line for page in doc.pages for line in page.lines if "grille" in line.text)
    answer.fields["base_salary"] = answer.fields["employee_name"].model_copy(
        update={"raw": "1 100,000", "line_id": grid_line.line_id})
    response = build_payslip_response(_request(case), doc, answer, profile=CONTRACT_PROFILE)
    assert response["result"]["fields"]["base_salary"]["value"] is None
    assert response["result"]["fields"]["base_salary"]["citation_id"] is None


# ------------------------------------------------------------ Gemini : consignes et routage


def test_contract_prompt_and_output_ask_for_every_contract_field() -> None:
    doc = _read(DOCS_DIR / CASES["DS3-C01"]["requete"]["file_name"])
    prompt = build_prompt(doc, "contrat_travail")
    assert "contrats de travail" in prompt and "pas de type de contrat tiré d'une date de fin" in prompt
    assert all(f"- {name} :" in prompt for name in CONTRACT_FIELDS)
    assert set(CONTRACT_FIELD_GUIDE) == set(CONTRACT_FIELDS) <= set(GeminiContractOutput.model_fields)
    assert "[p1_l1]" in prompt
    assert "fiches de paie" in build_prompt(doc)  # sans type : les consignes de la fiche de paie, inchangées


class SequenceClient:
    """Faux client Gemini : renvoie les réponses préparées dans l'ordre et garde les prompts reçus."""

    def __init__(self, *answers: GeminiPayslipAnswer | dict[str, Any]) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []
        self.models = self

    def generate_content(self, *, model: str, contents: str, config: dict[str, Any]) -> Any:
        self.prompts.append(contents)
        answer = self.answers.pop(0)
        return type("R", (), {"text": json.dumps(answer)})()


def _output(case: dict[str, Any], doc: Any, fields: dict[str, Any], document_type: str) -> dict[str, Any]:
    answer = _perfect_gemini(case, doc)
    raw = {name: answer.fields[name].model_dump() if name in answer.fields else {"raw": None, "line_id": None}
           for name in fields}
    return {"document_type": document_type, **raw,
            "pay_lines": [line.model_dump() for line in answer.pay_lines]}


def test_expected_contract_uses_the_contract_fields_in_one_call() -> None:
    case = CASES["DS3-C02"]
    doc = _read(DOCS_DIR / case["requete"]["file_name"])
    client = SequenceClient(_output(case, doc, CONTRACT_FIELDS, "contrat_travail"))
    response = pipeline.analyze_payslip_pdf(DOCS_DIR / case["requete"]["file_name"], _request(case), client=client)
    assert len(client.prompts) == 1 and "contrats de travail" in client.prompts[0]
    assert response["status"] == "ok" and response["result"]["fields"]["contract_type"]["value"] == "CDD"


def test_contract_without_expected_type_is_read_again_with_the_contract_fields() -> None:
    case = CASES["DS3-C01"]
    doc = _read(DOCS_DIR / case["requete"]["file_name"])
    empty_payslip = {"document_type": "contrat_travail", **{n: {"raw": None, "line_id": None} for n in PAYSLIP_FIELDS},
                     "pay_lines": []}
    client = SequenceClient(empty_payslip, _output(case, doc, CONTRACT_FIELDS, "contrat_travail"))
    response = pipeline.analyze_payslip_pdf(DOCS_DIR / case["requete"]["file_name"],
                                            _request(case, expected_type=None), client=client)
    assert len(client.prompts) == 2 and "contrats de travail" in client.prompts[1]
    assert response["result"]["document_type"] == "contrat_travail"
    assert response["result"]["fields"]["contract_type"]["value"] == "CDI"


def test_payslip_expected_but_contract_read_is_not_read_again() -> None:
    case = CASES["DS3-C01"]
    empty_payslip = {"document_type": "contrat_travail", **{n: {"raw": None, "line_id": None} for n in PAYSLIP_FIELDS},
                     "pay_lines": []}
    client = SequenceClient(empty_payslip)
    response = pipeline.analyze_payslip_pdf(DOCS_DIR / case["requete"]["file_name"],
                                            _request(case, expected_type="fiche_de_paie"), client=client)
    assert len(client.prompts) == 1  # DS1 attendait une fiche de paie : pas de deuxième appel
    assert response["status"] == "refus"  # aucune valeur de fiche de paie : « citation ou silence »


# ------------------------------------------------------------ service LIVE


def test_live_service_reads_a_contract_from_the_card_storage(tmp_path: Any) -> None:
    import shutil

    from src.document_intelligence.service import handle_request

    case = CASES["DS3-C07"]
    name = case["requete"]["file_name"]
    folder = tmp_path / "cards" / "case_042" / "documents" / case["doc_id"]
    folder.mkdir(parents=True)
    shutil.copy(DOCS_DIR / name, folder / name)
    doc = _read(DOCS_DIR / name)
    client = SequenceClient(_output(case, doc, CONTRACT_FIELDS, "contrat_travail"))
    response = handle_request(_request(case).model_dump(mode="json"), storage_root_dir=tmp_path, client=client)
    DS3Response.model_validate(response)
    assert response["status"] == "ok" and response["mode"] == "live"
    assert response["result"]["fields"]["contract_type"]["value"] == "CDI"
    assert response["result"]["summary"].startswith("عقد شغل")


def test_gemini_eval_scores_contracts_on_the_contract_fields() -> None:
    from src.document_intelligence.evaluation.run_gemini_eval import score_case

    case = CASES["DS3-C03"]
    doc = _read(DOCS_DIR / case["requete"]["file_name"])
    response = build_payslip_response(_request(case), doc, _perfect_gemini(case, doc), profile=CONTRACT_PROFILE)
    score = score_case(case, response)
    assert set(score.fields) == set(CONTRACT_FIELDS)
    assert score.count() == {"correct": len(CONTRACT_FIELDS)}
    response["result"]["fields"]["contract_type"]["value"] = "CDD"  # un CDD déduit de la date de fin
    assert score_case(case, response).fields["contract_type"][0] == "invention"


# ------------------------------------------------------------ revue DS1 de la PR #120 : type à déterminer, devise


def _edited(doc: Any, old: str, new: str) -> Any:
    """Copie du document intermédiaire où une ligne est remplacée (reproductions de la revue DS1, PR #120)."""
    copy = doc.model_copy(deep=True)
    for page in copy.pages:
        for i, line in enumerate(page.lines):
            if line.text == old:
                page.lines[i] = line.model_copy(update={"text": new})
                return copy
    raise AssertionError(f"ligne « {old} » introuvable")


def _contract_response(case_id: str, doc: Any, **raw: str) -> dict[str, Any]:
    case = CASES[case_id]
    answer = _perfect_gemini(case, read_pdf(DOCS_DIR / case["requete"]["file_name"]))
    for name, value in raw.items():
        answer.fields[name] = answer.fields[name].model_copy(update={"raw": value})
    response = build_payslip_response(_request(case), doc, answer, profile=CONTRACT_PROFILE)
    DS3Response.model_validate(response)
    return response


def test_type_to_be_determined_is_not_a_cdd_through_the_whole_assembly() -> None:
    doc = read_pdf(DOCS_DIR / CASES["DS3-C01"]["requete"]["file_name"])
    doc = _edited(doc, "Type de contrat : Contrat à durée indéterminée", "Type de contrat : Durée à déterminer")
    response = _contract_response("DS3-C01", doc, contract_type="Durée à déterminer")
    field = response["result"]["fields"]["contract_type"]
    assert field["value"] is None and field["unreadable_reason"] == "valeur_incoherente"
    assert field["citation_id"]  # la ligne imprimée reste citée : l'utilisateur voit « Durée à déterminer »


def test_salary_in_dinars_is_returned_without_warning() -> None:
    response = _contract_response("DS3-C01", read_pdf(DOCS_DIR / CASES["DS3-C01"]["requete"]["file_name"]))
    salary = response["result"]["fields"]["base_salary"]
    assert (salary["value"], salary["currency"], salary["unreadable_reason"]) == ("641.013", "TND", None)
    assert not [w for w in response["warnings"] if w.startswith("base_salary")]


def test_salary_without_currency_is_not_usable_but_stays_cited() -> None:
    """Revue DS1 (Achref) : DS3-C01 sans « dinars » sur la ligne du salaire -> plus de montant exploitable."""
    doc = read_pdf(DOCS_DIR / CASES["DS3-C01"]["requete"]["file_name"])
    doc = _edited(doc, "Salaire de base : 641,013 dinars, payé mensuel", "Salaire de base : 641,013, payé mensuel")
    response = _contract_response("DS3-C01", doc)
    salary = response["result"]["fields"]["base_salary"]
    assert salary["value"] is None and salary["unreadable_reason"] == "valeur_incoherente"
    cited = {c["citation_id"]: c["excerpt"] for c in response["citations"]}
    assert "641,013" in cited[salary["citation_id"]]  # la valeur imprimée reste visible dans la citation
    assert response["result"]["complete"] is False
    expected = (f"base_salary : devise non établie sur la ligne {salary['citation_id']} (aucun dinar tunisien "
                "imprimé) ; montant non renvoyé, la citation garde le texte imprimé. Confirmer la devise avant tout "
                "calcul.")
    assert expected in response["warnings"]


@pytest.mark.parametrize("case_id", ["DS3-C02", "DS3-C07"])
def test_golden_salaries_without_currency_are_not_usable(case_id: str) -> None:
    response = _contract_response(case_id, read_pdf(DOCS_DIR / CASES[case_id]["requete"]["file_name"]))
    salary = response["result"]["fields"]["base_salary"]
    assert (salary["value"], salary["unreadable_reason"]) == (None, "valeur_incoherente")
    assert salary["citation_id"] and response["result"]["complete"] is False


@pytest.mark.parametrize("printed", [
    "641,013 CAD", "641,013 JPY", "641,013 SAR", "641,013 dinars algériens", "641,013 dinars libyens",
    "641,013 dinars koweïtiens", "641,013 DZD", "641,013 euros", "641,013 €", "USD 641,013",
    "641,013 dinars (soit 200 EUR)",  # deux devises sur la ligne : ambiguë
])
def test_foreign_or_ambiguous_currency_never_gives_a_tnd_amount(printed: str) -> None:
    """Revue DS4 (Ghofrane) : CAD, JPY, SAR, dinars algériens… jamais rendus en TND, et pas de message « aucune
    devise » trompeur."""
    doc = read_pdf(DOCS_DIR / CASES["DS3-C01"]["requete"]["file_name"])
    doc = _edited(doc, "Salaire de base : 641,013 dinars, payé mensuel", f"Salaire de base : {printed}, payé mensuel")
    response = _contract_response("DS3-C01", doc)
    salary = response["result"]["fields"]["base_salary"]
    assert salary["value"] is None and salary["unreadable_reason"] == "valeur_incoherente"
    assert salary["citation_id"] and response["result"]["complete"] is False
    messages = [w for w in response["warnings"] if w.startswith("base_salary")]
    assert len(messages) == 1 and "devise autre que le dinar tunisien, ou ambiguë" in messages[0]


@pytest.mark.parametrize("printed", ["641,013 DT", "641,013 D.T.", "TND 641,013", "641,013 dinars tunisiens"])
def test_tunisian_dinar_forms_give_the_amount(printed: str) -> None:
    doc = read_pdf(DOCS_DIR / CASES["DS3-C01"]["requete"]["file_name"])
    doc = _edited(doc, "Salaire de base : 641,013 dinars, payé mensuel", f"Salaire de base : {printed}, payé mensuel")
    salary = _contract_response("DS3-C01", doc)["result"]["fields"]["base_salary"]
    assert (salary["value"], salary["currency"]) == ("641.013", "TND")


@pytest.mark.parametrize(("printed", "expected"), [
    ("Prime de transport : 56,000", None),  # aucune devise
    ("Prime de transport : 56,000 DT", "56.000"),
    ("Prime de transport : 56,000 CAD", None),
    ("Prime de transport : 56,000 dinars algériens", None),
])
def test_contract_bonuses_follow_the_same_currency_rule(printed: str, expected: str | None) -> None:
    """Revue DS4 : les primes du contrat suivent la même règle que le salaire."""
    doc = read_pdf(DOCS_DIR / CASES["DS3-C01"]["requete"]["file_name"])
    doc = _edited(doc, "Prime de transport : 56,000", printed)
    lines = _contract_response("DS3-C01", doc)["result"]["pay_lines"]
    assert [(p["amount"], bool(p["citation_id"])) for p in lines] == [(expected, True)]
    assert lines[0]["unreadable_reason"] == (None if expected else "valeur_incoherente")


def test_salary_in_euros_is_never_returned_as_dinars() -> None:
    doc = read_pdf(DOCS_DIR / CASES["DS3-C01"]["requete"]["file_name"])
    doc = _edited(doc, "Salaire de base : 641,013 dinars, payé mensuel",
                  "Salaire de base : 641,013 euros, payé mensuel")
    response = _contract_response("DS3-C01", doc)
    salary = response["result"]["fields"]["base_salary"]
    assert salary["value"] is None and salary["unreadable_reason"] == "valeur_incoherente"
    assert salary["citation_id"] and response["result"]["complete"] is False
    assert any("devise autre que le dinar" in w for w in response["warnings"])


@pytest.mark.parametrize("printed", ["641013 millimes par mois", "641013 millime", "641013 مليم شهريا",
                                     "641013 مليما", "641 dinars 13 millimes"])
def test_salary_in_millimes_is_never_returned_as_dinars(printed: str) -> None:
    """Revue DS1 de la PR #120 (Achref) : « 641013 millimes » ne devient jamais 641013.000 TND, rien n'est converti."""
    doc = read_pdf(DOCS_DIR / CASES["DS3-C01"]["requete"]["file_name"])
    doc = _edited(doc, "Salaire de base : 641,013 dinars, payé mensuel", f"Salaire de base : {printed}")
    raw = printed.split()[0]
    response = _contract_response("DS3-C01", doc, base_salary=raw)
    salary = response["result"]["fields"]["base_salary"]
    assert (salary["value"], salary["unreadable_reason"]) == (None, "valeur_incoherente")
    assert salary["citation_id"] and response["result"]["complete"] is False
    messages = [w for w in response["warnings"] if w.startswith("base_salary")]
    assert len(messages) == 1 and "millimes (sous-unité du dinar)" in messages[0]


@pytest.mark.parametrize("printed", ["Prime de transport : 56000 millimes", "Prime de transport : 56000 مليم"])
def test_contract_bonus_in_millimes_is_never_returned_as_dinars(printed: str) -> None:
    doc = read_pdf(DOCS_DIR / CASES["DS3-C01"]["requete"]["file_name"])
    doc = _edited(doc, "Prime de transport : 56,000", printed)
    case = CASES["DS3-C01"]
    answer = _perfect_gemini(case, read_pdf(DOCS_DIR / case["requete"]["file_name"]))
    answer.pay_lines = [p.model_copy(update={"amount": "56000"})
                        for p in answer.pay_lines]
    response = build_payslip_response(_request(case), doc, answer, profile=CONTRACT_PROFILE)
    DS3Response.model_validate(response)
    (line,) = response["result"]["pay_lines"]
    assert line["amount"] is None and line["citation_id"] and line["unreadable_reason"] == "valeur_incoherente"
    assert any("millimes (sous-unité du dinar)" in w for w in response["warnings"])


@pytest.mark.parametrize("printed", ["641,013 TND cad", "641,013 dinars usd", "641,013 dinars, Devise : TND, Devise : cad",
                                     "641,013 cad", "641,013 D.T. cad", "641,013 د.ت cad", "641,013 D.T usd"])
def test_contradictory_or_lowercase_currency_never_gives_a_tnd_amount(printed: str) -> None:
    """Revue DS4 de la PR #120 (Ghofrane) : codes ISO en minuscules et déclarations de devise contradictoires."""
    doc = read_pdf(DOCS_DIR / CASES["DS3-C01"]["requete"]["file_name"])
    doc = _edited(doc, "Salaire de base : 641,013 dinars, payé mensuel", f"Salaire de base : {printed}")
    response = _contract_response("DS3-C01", doc)
    salary = response["result"]["fields"]["base_salary"]
    assert (salary["value"], salary["unreadable_reason"]) == (None, "valeur_incoherente")
    assert salary["citation_id"] and response["result"]["complete"] is False
    assert any(w.startswith("base_salary : devise autre que le dinar tunisien") for w in response["warnings"])


def test_rejected_bonus_makes_the_result_incomplete() -> None:
    """Revue DS4 de la PR #120 : une prime proposée par Gemini mais introuvable sur la ligne citée n'est pas
    renvoyée, et le résultat est incomplet (ce peut être une prime réelle mal localisée). Démonstratif : le même
    contrat est d'abord complet, puis ne l'est plus après le rejet de la prime."""
    from src.document_intelligence.extraction.assemble import RawPayLine

    case = CASES["DS3-C04"]  # contrat attendu complet, sans prime
    doc = read_pdf(DOCS_DIR / case["requete"]["file_name"])
    answer = _perfect_gemini(case, doc)
    before = build_payslip_response(_request(case), doc, answer, profile=CONTRACT_PROFILE)
    assert before["result"]["complete"] is True and before["result"]["pay_lines"] == []

    line_id = doc.pages[0].lines[0].line_id  # une vraie ligne, qui n'imprime ni ce libellé ni ce montant
    answer.pay_lines = [RawPayLine(label="Prime de panier", amount="99,000", line_id=line_id)]
    after = build_payslip_response(_request(case), doc, answer, profile=CONTRACT_PROFILE)
    assert after["result"]["pay_lines"] == []
    assert after["result"]["complete"] is False
