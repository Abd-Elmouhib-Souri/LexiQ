"""Permanent integration tests for DS5, S7 and S8."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.track_a_legal.v1_case_analysis import analyze_case_v1
from src.track_a_legal.v1_legal_deliverables_s7 import (
    generate_legal_deliverables_s7,
)
from src.track_a_legal.v1_legal_report_s8 import (
    generate_legal_report_s8,
)
from src.track_a_legal.v1_ds5_legal_context import (
    build_ds5_legal_context,
)


# Load official reference fixtures.
ROOT = Path(__file__).resolve().parents[3]


def load_json(relative_path):
    return json.loads(
        (ROOT / relative_path).read_text(encoding="utf-8-sig")
    )


CASES = load_json(
    "data/mock_cards/track_a_case_cards_v1.json"
)

REQUESTS = load_json(
    "data/mock_cards/track_b_rapport_demo.v1.json"
)

RESPONSES = load_json(
    "src/track_b_accounting/tests/references/"
    "track_b_rapport_demo.v1.json"
)

RESPONSE_MAP = {
    response["request_id"]: response
    for response in RESPONSES
}


@pytest.fixture
def inputs():
    """Build independent inputs for a fictitious DS4 case."""
    request = deepcopy(CASES[0])
    analysis = analyze_case_v1(request)

    exchanges = [
        {
            "case_id": request["case_id"],
            "request": deepcopy(item),
            "response": deepcopy(RESPONSE_MAP[item["request_id"]]),
        }
        for item in REQUESTS
    ]

    return request, analysis, exchanges


def build_documents(inputs):
    """Generate the enriched S7 and S8 documents."""
    request, analysis, exchanges = inputs

    s7 = generate_legal_deliverables_s7(
        analysis,
        ds5_exchanges=exchanges,
    )

    s8 = generate_legal_report_s8(
        request, analysis, s7
    )

    return s7, s8


def assert_legal_safety(value):
    """Check legal safety recursively."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("legal_conclusion", "salary_debt"):
                assert item is None

            if key in (
                "lawyer_validated",
                "legal_applicability_confirmed",
                "eligible_for_legal_conclusion",
                "difference_is_salary_debt",
            ):
                assert item is False

            assert_legal_safety(item)

    elif isinstance(value, list):
        for item in value:
            assert_legal_safety(item)


def test_backward_compatibility(inputs):
    """Keep the original documents unchanged without DS5."""
    request, analysis, _ = inputs

    baseline_s7 = generate_legal_deliverables_s7(analysis)
    baseline_s8 = generate_legal_report_s8(
        request, analysis, baseline_s7
    )

    assert "ds5_salary_context" not in baseline_s7
    assert "ds5_salary_context" not in baseline_s8

    s7, s8 = build_documents(inputs)

    assert s7["sections"] == baseline_s7["sections"]
    assert s8["sections"] == baseline_s8["sections"]
    assert len(s7["sections"]) == 5
    assert len(s8["sections"]) == 10


def test_official_exchange_propagation(inputs):
    """Preserve all nine original exchanges."""
    _, _, exchanges = inputs
    s7, s8 = build_documents(inputs)

    context = s8["ds5_salary_context"]
    assert context == s7["ds5_salary_context"]
    assert context["association_status"] == "caller_declared"

    assessments = context["salary_assessments"]
    assert len(assessments) == 9

    for exchange, assessment in zip(exchanges, assessments):
        assert assessment["original_request"] == exchange["request"]
        assert assessment["original_response"] == exchange["response"]


def test_recursive_legal_safety(inputs):
    """Never generate automatic legal or salary conclusions."""
    s7, s8 = build_documents(inputs)

    assert_legal_safety(s7)
    assert_legal_safety(s8)


def test_refusal_preservation(inputs):
    """Preserve DS5 refusals without legal interpretation."""
    _, s8 = build_documents(inputs)

    assessments = s8["ds5_salary_context"]["salary_assessments"]

    refusal = next(
        item for item in assessments
        if item["ds5_status"] == "refus"
    )

    assert refusal["assessment_status"] == "insufficient_evidence"
    assert refusal["line_assessments"] == []


def test_deep_copy_isolation(inputs):
    """Prevent mutations between source inputs and documents."""
    original_inputs = deepcopy(inputs)
    s7, s8 = build_documents(inputs)
    original_s7 = deepcopy(s7)

    s8["ds5_salary_context"]["salary_assessments"][0][
        "original_request"
    ]["params"]["population"] = "TEST"

    assert inputs == original_inputs
    assert s7 == original_s7


def test_empty_optional_context(inputs):
    """Handle an explicitly empty DS5 contribution."""
    request, analysis, _ = inputs

    s7 = generate_legal_deliverables_s7(
        analysis,
        ds5_exchanges=[],
    )

    s8 = generate_legal_report_s8(
        request, analysis, s7
    )

    context = s8["ds5_salary_context"]

    assert context["assessment_status"] == "not_provided"
    assert context["salary_assessments"] == []


@pytest.mark.parametrize("scenario", [
    "cross_case",
    "salary_debt",
    "lawyer_validation",
    "legal_conclusion",
    "salary_amount",
    "missing_response",
    "invalid_context",
    "duplicate_assessment",
])
def test_reject_manipulated_s7_context(inputs, scenario):
    """Reject inconsistent or unsafe S7 salary contributions."""
    request, analysis, _ = inputs
    s7, _ = build_documents(inputs)

    context = s7["ds5_salary_context"]
    assessments = context["salary_assessments"]

    if scenario == "cross_case":
        context["case_id"] = "CASE-OTHER"

    elif scenario == "salary_debt":
        context["salary_debt"] = "1000.000"

    elif scenario == "lawyer_validation":
        context["lawyer_validated"] = True

    elif scenario == "legal_conclusion":
        context["legal_conclusion"] = "INVALID"

    elif scenario == "salary_amount":
        assessments[0]["line_assessments"][0][
            "original_line"
        ]["montant_imprime"] = "999999.000"

    elif scenario == "missing_response":
        assessments[0].pop("original_response")

    elif scenario == "invalid_context":
        s7["ds5_salary_context"] = None

    elif scenario == "duplicate_assessment":
        assessments.append(deepcopy(assessments[0]))

    with pytest.raises(ValueError):
        generate_legal_report_s8(
            request, analysis, s7
        )


@pytest.mark.parametrize("scenario", [
    "empty_case_id",
    "invalid_exchanges_type",
    "invalid_exchange_type",
    "invalid_exchange_structure",
    "cross_case_exchange",
    "duplicate_request",
    "invalid_response",
])
def test_reject_invalid_context_inputs(inputs, scenario):
    """Protect the initial DS5 context construction."""
    request, _, exchanges = inputs
    case_id = request["case_id"]

    if scenario == "empty_case_id":
        case_id = ""

    elif scenario == "invalid_exchanges_type":
        exchanges = {}

    elif scenario == "invalid_exchange_type":
        exchanges = [None]

    elif scenario == "invalid_exchange_structure":
        exchanges = [{"case_id": case_id}]

    elif scenario == "cross_case_exchange":
        exchanges[0]["case_id"] = "CASE-OTHER"

    elif scenario == "duplicate_request":
        exchanges.append(deepcopy(exchanges[0]))

    elif scenario == "invalid_response":
        exchanges[0]["response"]["request_id"] = "INVALID"

    with pytest.raises(ValueError):
        build_ds5_legal_context(case_id, exchanges)


def test_independent_professional_hypotheses(inputs):
    """Preserve independent classifications without merging them."""
    _, s8 = build_documents(inputs)

    assessments = s8["ds5_salary_context"]["salary_assessments"]

    assert assessments[0]["professional_context"]["population"]["value"] == "admin_tech"
    assert assessments[1]["professional_context"]["population"]["value"] == "execution"

    assessments[0]["professional_context"]["population"]["value"] = "TEST"

    assert assessments[1]["professional_context"]["population"]["value"] == "execution"
