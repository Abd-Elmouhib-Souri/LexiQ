from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_v1_ds3_contract_context import (
    contract_response,
)

from src.track_a_legal.v1_ds3_contract_payroll_context import (
    build_contract_payroll_context,
)


def payslip_response():
    response = contract_response()
    response["request_id"] = "REQ-PAY-001"
    response["document_id"] = "PAY-001"
    response["result"]["document_type"] = "fiche_de_paie"

    response["result"]["fields"]["base_salary"]["value"] = "641.013"

    response["citations"][0]["document_id"] = "PAY-001"
    response["citations"][0]["excerpt"] = "Salaire imprime : 641,013 TND"

    return response


def build(contract, payslip, **changes):
    arguments = {
        "contract_response": contract,
        "payslip_response": payslip,
        "case_id": "CASE-001",
        "subject_id": "PERSON-001",
        "contract_evidence_id": "E-CONTRACT",
        "payslip_evidence_id": "E-PAY",
    }

    arguments.update(changes)
    return build_contract_payroll_context(**arguments)




def set_salary_unit(
    response,
    name,
    value,
    *,
    confidence=0.99,
    cited=True,
):
    if value is None:
        return

    citation_id = None

    if cited:
        citation_id = f"UNIT-{name}"

        response["citations"].append({
            "citation_id": citation_id,
            "document_id": response["document_id"],
            "page": 1,
            "bbox": None,
            "excerpt": f"{name}: {value}",
        })

    response["result"]["fields"][name] = {
        "value": value,
        "value_type": "enum",
        "confidence": confidence,
        "citation_id": citation_id,
        "unreadable_reason": None,
    }


def test_distinct_salary_observations():
    contract = contract_response()
    payslip = payslip_response()

    set_salary_unit(contract, "salary_unit", "mensuel")
    set_salary_unit(payslip, "pay_mode", "mensuel")

    result = build(contract, payslip)

    left = result["contractual_salary"]
    right = result["printed_salary"]

    assert left["semantic_role"] == "contractual_base_salary"
    assert right["semantic_role"] == "printed_base_salary"

    assert left["original_field"]["value"] == "700.000"
    assert right["original_field"]["value"] == "641.013"

    assert left["original_citation"] == contract["citations"][0]
    assert right["original_citation"] == payslip["citations"][0]

    assert left["document_id"] != right["document_id"]
    assert left["evidence_id"] != right["evidence_id"]

    assert result["observed_amounts_differ"] is True
    assert result["comparability_status"] == "not_established"


def test_equal_amounts():
    payslip = payslip_response()
    payslip["result"]["fields"]["base_salary"]["value"] = "700.000"
    payslip["citations"][0]["excerpt"] = "Salaire imprime : 700,000 TND"

    contract = contract_response()

    set_salary_unit(contract, "salary_unit", "mensuel")
    set_salary_unit(payslip, "pay_mode", "mensuel")

    result = build(contract, payslip)

    assert result["observed_amounts_differ"] is False
    assert result["comparability_status"] == "not_established"


def test_unsupported_currency_is_rejected():
    payslip = payslip_response()
    payslip["result"]["fields"]["base_salary"]["currency"] = "EUR"
    payslip["citations"][0]["excerpt"] = "Salaire imprime : 641,013 EUR"

    with pytest.raises(ValueError, match="Invalid DS3 schema field"):
        build(contract_response(), payslip)



def test_no_automatic_legal_or_payroll_inference():
    result = build(contract_response(), payslip_response())

    assert result["legal_contradiction_established"] is False
    assert result["payroll_period_inferred"] is False
    assert result["eligible_for_payroll_calculation"] is False
    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None
    assert result["salary_claim"] is None

    assert result["contractual_salary"]["user_confirmed"] is False
    assert result["printed_salary"]["user_confirmed"] is False


def test_original_documents_are_isolated():
    contract = contract_response()
    payslip = payslip_response()

    original_contract = deepcopy(contract)
    original_payslip = deepcopy(payslip)

    result = build(contract, payslip)

    result["contractual_salary"]["original_field"]["value"] = "999.000"
    result["printed_salary"]["original_field"]["value"] = "888.000"

    assert contract == original_contract
    assert payslip == original_payslip

    assert result["contract_context"]["original_response"] == original_contract
    assert result["original_payslip_response"] == original_payslip


@pytest.mark.parametrize("mutation", [
    "foreign_case",
    "foreign_card",
    "duplicate_document",
    "duplicate_evidence",
    "foreign_citation",
    "unknown_citation",
    "wrong_document_type",
])
def test_invalid_document_associations_are_rejected(mutation):
    contract = contract_response()
    payslip = payslip_response()

    changes = {}

    if mutation == "foreign_case":
        payslip["case_id"] = "OTHER-CASE"

    elif mutation == "foreign_card":
        payslip["card_id"] = "OTHER-CARD"

    elif mutation == "duplicate_document":
        payslip["document_id"] = contract["document_id"]
        payslip["citations"][0]["document_id"] = contract["document_id"]

    elif mutation == "duplicate_evidence":
        changes["payslip_evidence_id"] = "E-CONTRACT"

    elif mutation == "foreign_citation":
        payslip["citations"][0]["document_id"] = "OTHER-DOC"

    elif mutation == "unknown_citation":
        payslip["result"]["fields"]["base_salary"]["citation_id"] = "UNKNOWN"

    elif mutation == "wrong_document_type":
        payslip["result"]["document_type"] = "contrat_travail"

    with pytest.raises(ValueError):
        build(contract, payslip, **changes)


@pytest.mark.parametrize(
    "left,right,confidence,expected",
    [
        (48, 42, 0.99, True),
        (42, 42, 0.99, False),
        (48, 42, 0.89999, None),
        (None, 42, 0.99, None),
        (48, None, 0.99, None),
    ],
)
def test_work_hours_observations(
    left, right, confidence, expected
):
    contract = contract_response()
    payslip = payslip_response()

    for response, value, score in (
        (contract, left, confidence),
        (payslip, right, 0.99),
    ):
        if value is not None:
            response["result"]["fields"]["work_hours_regime"] = {
                "value": str(value),
                "value_type": "entier",
                "confidence": score,
                "citation_id": "C1",
                "unreadable_reason": None,
            }

            response["citations"][0]["excerpt"] += (
                f" ; {value} h/semaine"
            )

    result = build(contract, payslip)

    assert result["observed_work_hours_differ"] is expected
    assert result["work_hours_comparability_status"] == "not_established"
    assert result["legal_contradiction_established"] is False
    assert result["legal_conclusion"] is None
    assert result["salary_claim"] is None

    for key in (
        "contractual_work_hours",
        "printed_work_hours",
    ):
        assert result[key]["user_confirmed"] is False


@pytest.mark.parametrize(
    "left_unit,right_mode,left_score,right_score,left_cited,right_cited,expected",
    [
        ("mensuel", "mensuel", 0.99, 0.99, True, True, True),
        ("mensuel", "mensuel", 0.90, 0.90, True, True, True),
        ("horaire", "mensuel", 0.99, 0.99, True, True, None),
        ("mensuel", "horaire", 0.99, 0.99, True, True, None),
        ("horaire", "horaire", 0.99, 0.99, True, True, None),
        ("journalier", "mensuel", 0.99, 0.99, True, True, None),
        ("mensuel", "journalier", 0.99, 0.99, True, True, None),
        (None, "mensuel", 0.99, 0.99, True, True, None),
        ("mensuel", None, 0.99, 0.99, True, True, None),
        (None, None, 0.99, 0.99, True, True, None),
        ("mensuel", "mensuel", 0.89999, 0.99, True, True, None),
        ("mensuel", "mensuel", 0.99, 0.89999, True, True, None),
        ("mensuel", "mensuel", 0.99, 0.99, False, True, "invalid_references"),
        ("mensuel", "mensuel", 0.99, 0.99, True, False, "invalid_references"),
    ],
)
def test_salary_unit_comparability(
    left_unit, right_mode,
    left_score, right_score,
    left_cited, right_cited,
    expected,
):
    contract = contract_response()
    payslip = payslip_response()

    set_salary_unit(
        contract,
        "salary_unit",
        left_unit,
        confidence=left_score,
        cited=left_cited,
    )

    set_salary_unit(
        payslip,
        "pay_mode",
        right_mode,
        confidence=right_score,
        cited=right_cited,
    )

    original_contract = deepcopy(contract)
    original_payslip = deepcopy(payslip)

    if expected == "invalid_references":
        with pytest.raises(
            ValueError,
            match="Invalid DS3 documentary references",
        ):
            build(contract, payslip)

        assert contract == original_contract
        assert payslip == original_payslip

        return

    result = build(contract, payslip)

    assert result["observed_amounts_differ"] is expected

    assert result["comparability_status"] == "not_established"
    assert result["legal_contradiction_established"] is False
    assert result["eligible_for_payroll_calculation"] is False
    assert result["unit_conversion_performed"] is False
    assert result["payroll_period_inferred"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None
    assert result["salary_claim"] is None

    assert contract == original_contract
    assert payslip == original_payslip


def test_salary_unit_hadil_reported_case():
    contract = contract_response()
    payslip = payslip_response()

    contract["result"]["fields"]["base_salary"]["value"] = "4.000"
    contract["citations"][0]["excerpt"] = "4,000 TND par heure"

    set_salary_unit(contract, "salary_unit", "horaire")
    set_salary_unit(payslip, "pay_mode", "mensuel")

    result = build(contract, payslip)

    assert result["observed_amounts_differ"] is None

    assert result["contractual_salary"]["original_field"]["value"] == "4.000"
    assert result["printed_salary"]["original_field"]["value"] == "641.013"

    assert result["contractual_salary_unit"]["original_field"]["value"] == "horaire"
    assert result["printed_pay_mode"]["original_field"]["value"] == "mensuel"


def test_salary_unit_observation_isolation():
    contract = contract_response()
    payslip = payslip_response()

    set_salary_unit(contract, "salary_unit", "mensuel")
    set_salary_unit(payslip, "pay_mode", "mensuel")

    original_contract = deepcopy(contract)
    original_payslip = deepcopy(payslip)

    result = build(contract, payslip)

    left = result["contractual_salary_unit"]
    right = result["printed_pay_mode"]

    assert left["user_confirmed"] is False
    assert right["user_confirmed"] is False

    assert left["original_citation"] == contract["citations"][-1]
    assert right["original_citation"] == payslip["citations"][-1]

    left["original_field"]["value"] = "horaire"
    right["original_citation"]["excerpt"] = "modified"

    assert contract == original_contract
    assert payslip == original_payslip


@pytest.mark.parametrize("side", ["contract", "payslip"])
def test_salary_low_confidence_prevents_comparison(side):
    contract = contract_response()
    payslip = payslip_response()

    set_salary_unit(contract, "salary_unit", "mensuel")
    set_salary_unit(payslip, "pay_mode", "mensuel")

    response = contract if side == "contract" else payslip

    response["result"]["fields"]["base_salary"]["confidence"] = 0.89999

    result = build(contract, payslip)

    assert result["observed_amounts_differ"] is None


@pytest.mark.parametrize("side", ["contract", "payslip"])
def test_salary_missing_citation_rejected_by_ds3(side):
    contract = contract_response()
    payslip = payslip_response()

    set_salary_unit(contract, "salary_unit", "mensuel")
    set_salary_unit(payslip, "pay_mode", "mensuel")

    response = contract if side == "contract" else payslip

    response["result"]["fields"]["base_salary"]["citation_id"] = None

    original_contract = deepcopy(contract)
    original_payslip = deepcopy(payslip)

    with pytest.raises(
        ValueError,
        match="Invalid DS3 documentary references",
    ):
        build(contract, payslip)

    assert contract == original_contract
    assert payslip == original_payslip
