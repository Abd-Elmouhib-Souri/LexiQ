"""Factures (D112) : normalisation, jeu de référence fictif, contrôles (devise, total) et chaîne complète, sans réseau.

Comme pour les contrats, la chaîne est testée avec un « Gemini parfait » qui recopie exactement le texte imprimé.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from src.document_intelligence.contract.v2.models import DS3Response
from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR, FICTIVE_MARK
from src.document_intelligence.evaluation.fictive_invoices import (
    INVOICES,
    INVOICES_GOLDEN_FILE,
    INVOICES_SOURCES_FILE,
    build_invoices_golden,
)
from src.document_intelligence.extraction import pipeline
from src.document_intelligence.extraction.assemble import (
    INVOICE_FIELDS,
    INVOICE_PROFILE,
    PAYSLIP_FIELDS,
    build_payslip_response,
)
from src.document_intelligence.extraction.gemini import INVOICE_FIELD_GUIDE, GeminiInvoiceOutput, build_prompt
from src.document_intelligence.extraction.normalize import normalize_currency, normalize_vat_rate
from src.document_intelligence.extraction.verify import RawField, contains_value
from src.document_intelligence.intermediate import PendingZone
from src.document_intelligence.service import handle_request
from src.document_intelligence.tests.test_document_intelligence_contracts import (
    SequenceClient,
    _output,
    _read,
    _request,
)
from src.document_intelligence.tests.test_document_intelligence_golden import _perfect_gemini

GOLDEN: dict[str, Any] = json.loads(INVOICES_GOLDEN_FILE.read_text(encoding="utf-8"))
CASES = {case["id"]: case for case in GOLDEN["cases"]}


def _cites_the_total_line(case: dict[str, Any], doc: Any, answer: Any) -> Any:
    """Le « Gemini parfait » cite la première ligne qui porte le montant ; pour le total HT, c'est parfois celle de
    l'unique article (même montant). Un bon lecteur cite la ligne du total : la dernière qui porte ce montant."""
    printed = case["texte_imprime"].get("total_ht")
    if printed:
        lines = [line for page in doc.pages for line in page.lines if contains_value(line.text, printed)]
        answer.fields["total_ht"] = answer.fields["total_ht"].model_copy(update={"line_id": lines[-1].line_id})
    return answer


def _response(case_id: str, **changes: Any) -> dict[str, Any]:
    case = CASES[case_id]
    doc = _read(DOCS_DIR / case["requete"]["file_name"])
    answer = _cites_the_total_line(case, doc, _perfect_gemini(case, doc))
    for name, raw in changes.items():
        answer.fields[name] = answer.fields[name].model_copy(update={"raw": raw})
    response = build_payslip_response(_request(case, "facture"), doc, answer, profile=INVOICE_PROFILE)
    DS3Response.model_validate(response)
    return response


# ------------------------------------------------------------ normalisation


@pytest.mark.parametrize(("printed", "expected"), [
    ("DT", "TND"), ("TND", "TND"), ("D.T.", "TND"), ("Dinars", "TND"), ("dinar tunisien", "TND"), ("دينار", "TND"),
    ("د.ت", "TND"), ("EUR", None), ("€", None), ("USD", None), ("Devise : DT", None),
])
def test_only_the_dinar_is_an_accepted_currency(printed: str, expected: str | None) -> None:
    assert normalize_currency(printed) == expected


@pytest.mark.parametrize(("printed", "expected"), [
    ("19 %", "19"), ("19%", "19"), ("7,00 %", "7"), ("TVA 13 %", "13"), ("% 7", "7"), ("١٩ %", "19"),
    ("18 %", "18"),  # ancien taux imprimé : rendu tel quel, jamais corrigé
    ("exonérée", None), ("6,5 %", None), ("7 % et 19 %", None), ("190 %", None),
])
def test_vat_rate_is_one_printed_integer_rate(printed: str, expected: str | None) -> None:
    assert normalize_vat_rate(printed) == expected


# ------------------------------------------------------------ jeu de référence


def test_invoices_golden_file_is_up_to_date() -> None:
    assert GOLDEN == json.loads(json.dumps(build_invoices_golden(), ensure_ascii=False)), (
        "Relancer : python -m src.document_intelligence.evaluation.fictive_invoices"
    )


def test_every_invoice_is_registered_fictive_and_native() -> None:
    registered = INVOICES_SOURCES_FILE.read_text(encoding="utf-8")
    for spec in INVOICES:
        assert spec.file_name in registered
        doc = _read(DOCS_DIR / spec.file_name)
        assert FICTIVE_MARK in [line.text for page in doc.pages for line in page.lines][:2]
        assert not any(page.pending_zones for page in doc.pages)
        assert set(spec.fields) <= set(INVOICE_FIELDS)
    assert {case["requete"]["expected_type"] for case in GOLDEN["cases"]} == {"facture"}
    assert {case["decision"] for case in GOLDEN["cases"]} == {"D112"}


# ------------------------------------------------------------ chaîne complète avec un « Gemini parfait »


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_invoice_pipeline_gives_the_expected_answer(case_id: str) -> None:
    case = CASES[case_id]
    response = _response(case_id)
    assert response["status"] == "ok"
    result = response["result"]
    attendu = case["attendu"]
    assert result["document_type"] == "facture" and set(result["fields"]) == set(INVOICE_FIELDS)
    for name in INVOICE_FIELDS:
        got, expected = result["fields"][name], attendu["fields"].get(name)
        assert got["value"] == expected, name
        reason = attendu.get("unreadable", {}).get(name, "absent_du_document")
        if expected is None:
            assert got["unreadable_reason"] == reason, name
        else:
            assert got["citation_id"] and got["unreadable_reason"] is None, name
    assert [(p["label"], p["amount"]) for p in result["pay_lines"]] == [
        (p["label"], p["amount"]) for p in attendu["pay_lines"]]
    assert result["complete"] is (attendu["issue"] == "ok")
    assert result["summary"].startswith("Facture" if case["requete"]["lang"] == "fr" else "فاتورة")


def test_summary_gives_number_date_and_total() -> None:
    assert _response("DS3-F01")["result"]["summary"] == "Facture n° F-2026-0142 du 2026-03-15, total TTC 1488.500 TND."
    assert _response("DS3-F02")["result"]["summary"] == "فاتورة عدد 207، بتاريخ 2026-02-05، المبلغ الجملي 322.000 د.ت."


def test_foreign_currency_returns_no_amount_but_keeps_the_citations() -> None:
    response = _response("DS3-F03")
    fields = response["result"]["fields"]
    for name in ("total_ht", "total_vat", "total_ttc"):
        assert fields[name]["value"] is None and fields[name]["unreadable_reason"] == "valeur_incoherente"
        assert fields[name]["citation_id"]  # l'utilisateur voit le montant imprimé et sa devise
    assert fields["vat_rate"]["value"] == "19"  # pas un montant
    assert response["result"]["pay_lines"][0]["amount"] is None
    assert any("autre que le dinar" in w for w in response["warnings"])
    assert response["result"]["complete"] is False


def test_amount_printed_with_a_foreign_currency_is_never_read_as_dinars() -> None:
    # Même sans devise lue, « 1 500,000 EUR » n'est pas un montant : valeur_incoherente, jamais 1500.000 TND.
    response = _response("DS3-F03", currency=None, total_ht="1 500,000 EUR")
    assert response["result"]["fields"]["total_ht"]["value"] is None


def test_wrong_printed_total_is_kept_with_a_warning() -> None:
    response = _response("DS3-F04")
    assert response["result"]["fields"]["total_ttc"]["value"] == "2391.000"
    expected = ("Total TTC imprimé (2391.000) différent de HT + TVA + timbre (2381.000) : écart 10.000 TND. Valeurs "
                "renvoyées telles qu'imprimées, à vérifier.")
    assert [w for w in response["warnings"] if "Total TTC" in w] == [expected]


@pytest.mark.parametrize("case_id", ["DS3-F01", "DS3-F02", "DS3-F06"])
def test_coherent_totals_give_no_warning(case_id: str) -> None:
    assert not [w for w in _response(case_id)["warnings"] if "Total TTC" in w]


def test_article_amount_taken_as_total_without_tax_counts_as_an_invention() -> None:
    # DS3-F05 n'imprime pas de total HT : si Gemini y recopie le montant de l'unique article, la vérification
    # l'accepte (le montant est bien sur la ligne citée) ; c'est l'évaluation qui le compte comme une invention.
    from src.document_intelligence.evaluation.run_gemini_eval import score_case

    case = CASES["DS3-F05"]
    response = _response("DS3-F05")
    response["result"]["fields"]["total_ht"]["value"] = "600.000"
    assert score_case(case, response).fields["total_ht"][0] == "invention"


# ------------------------------------------------------------ Gemini : consignes et routage


def test_invoice_prompt_and_output_ask_for_every_invoice_field() -> None:
    doc = _read(DOCS_DIR / CASES["DS3-F01"]["requete"]["file_name"])
    prompt = build_prompt(doc, "facture")
    assert "factures tunisiennes" in prompt and "Ne calcule jamais" in prompt
    assert all(f"- {name} :" in prompt for name in INVOICE_FIELDS)
    assert set(INVOICE_FIELD_GUIDE) == set(INVOICE_FIELDS) <= set(GeminiInvoiceOutput.model_fields)


def test_invoice_without_expected_type_is_read_again_with_the_invoice_fields() -> None:
    case = CASES["DS3-F01"]
    doc = _read(DOCS_DIR / case["requete"]["file_name"])
    empty_payslip = {"document_type": "facture", **{n: {"raw": None, "line_id": None} for n in PAYSLIP_FIELDS},
                     "pay_lines": []}
    client = SequenceClient(empty_payslip, _output(case, doc, INVOICE_FIELDS, "facture"))
    response = pipeline.analyze_payslip_pdf(DOCS_DIR / case["requete"]["file_name"],
                                            _request(case, expected_type=None), client=client)
    assert len(client.prompts) == 2 and "factures tunisiennes" in client.prompts[1]
    assert response["result"]["document_type"] == "facture"
    assert response["result"]["fields"]["invoice_number"]["value"] == "F-2026-0142"


def test_invoice_sent_as_a_payslip_is_still_refused() -> None:
    # DS3-05 du jeu des fiches de paie : DS1 attend une fiche de paie, la facture n'est pas relue (D44).
    case = CASES["DS3-F01"]
    empty_payslip = {"document_type": "facture", **{n: {"raw": None, "line_id": None} for n in PAYSLIP_FIELDS},
                     "pay_lines": []}
    client = SequenceClient(empty_payslip)
    response = pipeline.analyze_payslip_pdf(DOCS_DIR / case["requete"]["file_name"],
                                            _request(case, expected_type="fiche_de_paie"), client=client)
    assert len(client.prompts) == 1 and response["status"] == "refus"


# ------------------------------------------------------------ service LIVE et évaluation


def test_live_service_reads_a_docx_invoice(tmp_path: Path) -> None:
    case = CASES["DS3-F06"]
    name = case["requete"]["file_name"]
    folder = tmp_path / "cards" / "case_042" / "documents" / case["doc_id"]
    folder.mkdir(parents=True)
    shutil.copy(DOCS_DIR / name, folder / name)
    client = SequenceClient(_output(case, _read(DOCS_DIR / name), INVOICE_FIELDS, "facture"))
    response = handle_request(_request(case, "facture").model_dump(mode="json"), storage_root_dir=tmp_path,
                              client=client)
    DS3Response.model_validate(response)
    assert response["status"] == "ok" and response["mode"] == "live"
    fields = response["result"]["fields"]
    # Aucune devise imprimée : montants non renvoyés mais cités (revues DS1 et DS4 de la PR #120).
    assert fields["total_ttc"]["value"] is None and fields["total_ttc"]["citation_id"]
    assert fields["invoice_number"]["value"] == "CE-2026-077"
    assert fields["currency"]["unreadable_reason"] == "absent_du_document"


def test_gemini_eval_scores_invoices_on_the_invoice_fields() -> None:
    from src.document_intelligence.evaluation.run_gemini_eval import score_case

    case = CASES["DS3-F01"]
    score = score_case(case, _response("DS3-F01"))
    lines = {f"pay_lines[{line['label']}]" for line in case["attendu"]["pay_lines"]}  # articles notés aussi
    assert set(score.fields) == set(INVOICE_FIELDS) | lines
    assert score.count() == {"correct": len(INVOICE_FIELDS) + len(lines)}


# ------------------------------------------------------------ revue DS5 de la PR #122 : devise et total hors taxes


def _with(case_id: str, edit: Any, **raw: tuple[str | None, str | None]) -> dict[str, Any]:
    """Réponse sur une copie modifiée du document ; `raw` = champ -> (texte brut, ligne) renvoyés par Gemini."""
    case = CASES[case_id]
    doc = _read(DOCS_DIR / case["requete"]["file_name"])
    answer = _cites_the_total_line(case, doc, _perfect_gemini(case, doc))
    doc = edit(doc.model_copy(deep=True))
    for name, (value, line_id) in raw.items():
        answer.fields[name] = RawField(raw=value, line_id=line_id)
    response = build_payslip_response(_request(case, "facture"), doc, answer, profile=INVOICE_PROFILE)
    DS3Response.model_validate(response)
    return response


def _amounts(response: dict[str, Any]) -> list[str | None]:
    fields = response["result"]["fields"]
    return [fields[n]["value"] for n in ("total_ht", "total_vat", "stamp_duty", "total_ttc")]


def test_unreadable_currency_returns_no_amount() -> None:
    def add_zone(doc: Any) -> Any:
        doc.pages[0].pending_zones.append(PendingZone(zone_id="p1_z9", page=1, bbox=(0, 0, 10, 10)))
        return doc

    response = _with("DS3-F01", add_zone, currency=(None, "p1_z9"))
    assert response["result"]["fields"]["currency"]["unreadable_reason"] == "zone_illisible"
    assert _amounts(response) == [None, None, None, None]
    assert all(line["amount"] is None for line in response["result"]["pay_lines"])
    assert any(w.startswith("Devise illisible : montants non renvoyés") for w in response["warnings"])
    assert response["result"]["complete"] is False


def test_foreign_currency_printed_only_once_still_blocks_every_amount() -> None:
    # « Devise : EUR » sur une seule ligne, montants sans devise, et Gemini qui ne recopie pas la devise.
    def strip_eur(doc: Any) -> Any:
        for page in doc.pages:
            for i, line in enumerate(page.lines):
                if line.text != "Devise : EUR":
                    page.lines[i] = line.model_copy(update={"text": line.text.replace(" EUR", "")})
        return doc

    response = _with("DS3-F03", strip_eur, currency=(None, None))
    assert _amounts(response) == [None, None, None, None]
    assert any(w.startswith("Devise autre que le dinar imprimée dans le document") for w in response["warnings"])


def test_no_currency_printed_anywhere_gives_no_amount_but_keeps_the_citations() -> None:
    """Revues DS1 et DS4 de la PR #120 : sans dinar tunisien imprimé, aucun montant exploitable."""
    response = _response("DS3-F06")
    assert _amounts(response) == [None, None, None, None]
    fields = response["result"]["fields"]
    assert all(fields[n]["citation_id"] and fields[n]["unreadable_reason"] == "valeur_incoherente"
               for n in ("total_ht", "total_vat", "total_ttc"))
    assert all(line["amount"] is None and line["citation_id"] for line in response["result"]["pay_lines"])
    assert any(w.startswith("Devise non établie (aucun dinar tunisien imprimé dans la facture) : montants non "
                            "renvoyés") for w in response["warnings"])
    assert response["result"]["complete"] is False


def _strip_dinars(doc: Any) -> Any:
    for page in doc.pages:
        for i, line in enumerate(page.lines):
            page.lines[i] = line.model_copy(update={"text": line.text.replace(" DT", "").replace("دينار", "")})
    return doc


@pytest.mark.parametrize("lang", ["fr", "ar"])
def test_invoice_without_any_currency_states_no_amount_and_no_currency(lang: str) -> None:
    """Revue DS1 de la PR #122 (reproduction d'Achref) : DS3-F01 sans aucun « DT », devise non lue par Gemini.
    Aucun montant exploitable, aucune devise affirmée (ni sur les montants, ni dans le résumé FR/AR)."""
    case = CASES["DS3-F01"]
    doc = _read(DOCS_DIR / case["requete"]["file_name"])
    answer = _cites_the_total_line(case, doc, _perfect_gemini(case, doc))
    doc = _strip_dinars(doc.model_copy(deep=True))
    answer.fields["currency"] = RawField(raw=None, line_id=None)
    request = _request(case, "facture").model_copy(update={"lang": lang})
    response = build_payslip_response(request, doc, answer, profile=INVOICE_PROFILE)
    DS3Response.model_validate(response)
    result = response["result"]
    assert result["fields"]["currency"]["value"] is None
    for name in ("total_ht", "total_vat", "stamp_duty", "total_ttc"):
        field = result["fields"][name]
        assert (field["value"], field["currency"], field["unreadable_reason"]) == (None, None, "valeur_incoherente")
        assert field["citation_id"]  # le montant imprimé reste visible dans la citation
    assert all(line["amount"] is None and line["citation_id"] for line in result["pay_lines"])
    assert result["complete"] is False
    assert "TND" not in result["summary"] and "د.ت" not in result["summary"] and "1488" not in result["summary"]
    assert result["summary"] == ("Facture n° F-2026-0142 du 2026-03-15." if lang == "fr"
                                 else "فاتورة عدد F-2026-0142، بتاريخ 2026-03-15.")
    assert any(w.startswith("Devise non établie") for w in response["warnings"])


def test_invoice_in_millimes_only_gives_no_amount() -> None:
    """Revue DS1 de la PR #120 : « millimes » sans dinar nommé n'établit pas la devise de la facture."""
    case = CASES["DS3-F01"]
    doc = _read(DOCS_DIR / case["requete"]["file_name"])
    answer = _cites_the_total_line(case, doc, _perfect_gemini(case, doc))
    answer.fields["currency"] = RawField(raw=None, line_id=None)
    doc = _strip_dinars(doc.model_copy(deep=True))
    doc.pages[0].lines[0] = doc.pages[0].lines[0].model_copy(update={"text": "Montants exprimés en millimes"})
    response = build_payslip_response(_request(case, "facture"), doc, answer, profile=INVOICE_PROFILE)
    assert _amounts(response) == [None, None, None, None]
    assert any(w.startswith("Devise non établie") for w in response["warnings"])


def test_amount_in_words_with_millimes_does_not_block_the_invoice() -> None:
    """Une facture tunisienne écrit souvent son total en toutes lettres (« … dinars … millimes ») : le dinar est
    nommé, les montants des autres lignes restent ; seule la ligne qui imprime « millimes » ne donne pas de montant."""
    case = CASES["DS3-F01"]
    doc = _read(DOCS_DIR / case["requete"]["file_name"])
    answer = _cites_the_total_line(case, doc, _perfect_gemini(case, doc))
    doc = doc.model_copy(deep=True)
    doc.pages[0].lines.append(doc.pages[0].lines[-1].model_copy(update={
        "line_id": "p1_l99", "text": "Arrêtée à la somme de mille quatre cent quatre-vingt-huit dinars cinq cents millimes"}))
    response = build_payslip_response(_request(case, "facture"), doc, answer, profile=INVOICE_PROFILE)
    assert response["result"]["fields"]["total_ttc"]["value"] == "1488.500"


def test_amount_withheld_for_a_foreign_currency_asserts_no_currency() -> None:
    fields = _response("DS3-F03")["result"]["fields"]
    assert all(fields[n]["currency"] is None for n in ("total_ht", "total_vat", "total_ttc"))


def test_dinar_printed_elsewhere_is_enough_when_gemini_misses_the_currency() -> None:
    response = _with("DS3-F01", lambda doc: doc, currency=(None, None))
    assert _amounts(response) == ["1250.000", "237.500", "1.000", "1488.500"]
    assert not [w for w in response["warnings"] if "evise" in w] and response["result"]["complete"] is True


def test_total_without_tax_cited_on_an_article_line_is_not_returned() -> None:
    case = CASES["DS3-F05"]
    doc = _read(DOCS_DIR / case["requete"]["file_name"])
    article = next(line.line_id for page in doc.pages for line in page.lines if "Formation professionnelle" in line.text)
    response = _with("DS3-F05", lambda d: d, total_ht=("600,000", article))
    total_ht = response["result"]["fields"]["total_ht"]
    assert total_ht["value"] is None and total_ht["unreadable_reason"] == "valeur_incoherente"
    assert any("ce n'est pas un total imprimé" in w for w in response["warnings"])
