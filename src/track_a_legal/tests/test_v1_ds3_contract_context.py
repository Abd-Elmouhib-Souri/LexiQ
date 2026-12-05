from copy import deepcopy

import pytest

from src.track_a_legal.v1_ds3_contract_context import (
    build_contract_document_context,
)


def contract_response():
    return {
        "contract_version": "ds3.v2",
        "request_id": "REQ-CONTRACT-001",
        "case_id": "CASE-001",
        "computed_by": "document_intelligence.service",
        "mode": "live",
        "operation": "analyze_document",
        "status": "ok",
        "card_id": "CARD-001",
        "document_id": "CONTRACT-001",
        "refus": None,
        "meta": {
            "pipeline_version": "synthetic-test",
            "processing_ms": 1,
        },
        "warnings": [],
        "citations": [{
            "citation_id": "C1",
            "document_id": "CONTRACT-001",
            "page": 1,
            "bbox": None,
            "excerpt": "Salaire contractuel : 700,000 TND",
        }],
        "result": {
            "document_type": "contrat_travail",
            "document_type_confidence": 0.99,
            "languages": ["fr"],
            "page_count": 1,
            "complete": False,
            "summary": "Synthetic employment contract",
            "fields": {
                "base_salary": {
                    "value": "700.000",
                    "value_type": "montant",
                    "currency": "TND",
                    "confidence": 0.99,
                    "citation_id": "C1",
                    "unreadable_reason": None,
                },
            },
            "pay_lines": [],
        },
    }


def build(response):
    return build_contract_document_context(
        response=response,
        case_id="CASE-001",
        subject_id="PERSON-001",
        evidence_id="EVIDENCE-001",
    )


def test_contract_salary_is_not_printed_payroll_salary():
    response = contract_response()
    context = build(response)

    fact = context["observations"][0]

    assert fact["semantic_role"] == "contractual_base_salary"
    assert fact["original_field"]["value"] == "700.000"
    assert fact["original_field"]["currency"] == "TND"
    assert fact["original_citation"] == response["citations"][0]

    assert context["payroll_period"] is None
    assert context["eligible_for_payroll_calculation"] is False
    assert context["unit_conversion_performed"] is False
    assert context["salary_claim"] is None


def test_original_response_is_preserved_and_isolated():
    response = contract_response()
    original = deepcopy(response)

    context = build(response)

    assert context["original_response"] == original
    assert response == original

    context["original_response"]["result"]["fields"][
        "base_salary"
    ]["value"] = "999.000"

    assert response == original
    assert context["observations"][0]["original_field"][
        "value"
    ] == "700.000"


def test_no_automatic_confirmation_or_certification():
    context = build(contract_response())

    assert context["association_status"] == "caller_declared"
    assert context["official_authenticity_confirmed"] is False
    assert context["lawyer_validated"] is False
    assert context["legal_conclusion"] is None

    assert all(
        f["user_confirmed"] is False
        for f in context["observations"]
    )


def test_low_confidence_remains_unconfirmed():
    response = contract_response()
    response["result"]["fields"]["base_salary"][
        "confidence"
    ] = 0.89999

    context = build(response)
    fact = context["observations"][0]

    assert fact["original_field"]["confidence"] == 0.89999
    assert fact["user_confirmed"] is False
    assert context["eligible_for_payroll_calculation"] is False


@pytest.mark.parametrize("mutation", [
    "foreign_case",
    "missing_case",
    "wrong_type",
    "foreign_citation",
    "duplicate_citation",
    "unknown_citation",
    "mock_response",
])
def test_invalid_contract_provenance_is_rejected(mutation):
    response = contract_response()

    if mutation == "foreign_case":
        response["case_id"] = "OTHER-CASE"

    elif mutation == "missing_case":
        response["case_id"] = None

    elif mutation == "wrong_type":
        response["result"]["document_type"] = "fiche_de_paie"

    elif mutation == "foreign_citation":
        response["citations"][0]["document_id"] = "OTHER-DOC"

    elif mutation == "duplicate_citation":
        response["citations"].append(
            deepcopy(response["citations"][0])
        )

    elif mutation == "unknown_citation":
        response["result"]["fields"]["base_salary"][
            "citation_id"
        ] = "UNKNOWN"

    elif mutation == "mock_response":
        response["mode"] = "mock"
        response["computed_by"] = "document_intelligence.mock"

    with pytest.raises(ValueError):
        build(response)
