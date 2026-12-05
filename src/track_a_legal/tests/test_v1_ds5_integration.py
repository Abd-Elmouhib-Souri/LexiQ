"""Regression tests for the DS5 to DS4 integration."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.track_a_legal.v1_ds5_adapter import adapt_ds5_report
from src.track_a_legal.v1_ds5_contract import validate_ds5_exchange


# Locate the official DS5 reference fixtures.
ROOT = Path(__file__).resolve().parents[3]

REQUESTS = json.loads(
    (ROOT / "data/mock_cards/track_b_rapport_demo.v1.json")
    .read_text(encoding="utf-8-sig")
)

RESPONSES = json.loads(
    (
        ROOT
        / "src/track_b_accounting/tests/references"
        / "track_b_rapport_demo.v1.json"
    ).read_text(encoding="utf-8-sig")
)

RESPONSE_MAP = {
    response["request_id"]: response
    for response in RESPONSES
}


def test_official_fixture_coverage():
    """Ensure all official exchanges are uniquely correlated."""
    request_ids = {request["request_id"] for request in REQUESTS}

    assert len(REQUESTS) == len(request_ids) == 9
    assert len(RESPONSES) == len(RESPONSE_MAP) == 9
    assert request_ids == set(RESPONSE_MAP)


@pytest.mark.parametrize(
    "request_payload",
    REQUESTS,
    ids=[item["request_id"] for item in REQUESTS],
)
def test_official_ds5_exchange(request_payload):
    """Validate each official DS5 exchange."""
    response = RESPONSE_MAP[request_payload["request_id"]]
    validate_ds5_exchange(request_payload, response)


@pytest.mark.parametrize(
    "request_payload",
    REQUESTS,
    ids=[item["request_id"] for item in REQUESTS],
)
def test_adapter_preserves_exchange(request_payload):
    """Preserve original data and prohibit legal conclusions."""
    request = deepcopy(request_payload)
    response = deepcopy(RESPONSE_MAP[request["request_id"]])

    original_request = deepcopy(request)
    original_response = deepcopy(response)

    result = adapt_ds5_report(request, response)

    assert request == original_request
    assert response == original_response

    assert result["original_request"] == original_request
    assert result["original_response"] == original_response

    assert result["original_request"] is not request
    assert result["original_response"] is not response

    assert result["legal_conclusion"] is None
    assert result["salary_debt"] is None
    assert result["legal_applicability_confirmed"] is False
    assert result["lawyer_validated"] is False

    assert result["ds5_status"] == response["status"]

    if response["status"] != "ok":
        assert result["assessment_status"] == "insufficient_evidence"
        assert result["line_assessments"] == []
        return

    assert result["assessment_status"] == "pending_verification"

    lines = response["rapport"]["lignes"]
    assessments = result["line_assessments"]

    assert len(assessments) == len(lines)

    for line, assessment in zip(lines, assessments):
        assert assessment["original_line"] == line
        assert assessment["original_line"] is not line
        assert assessment["ds5_status"] == line["statut"]
        assert assessment["eligible_for_legal_conclusion"] is False
        assert assessment["difference_is_salary_debt"] is False


def test_incompatible_request_identifier():
    """Reject an incorrectly correlated response."""
    request = deepcopy(REQUESTS[0])
    response = deepcopy(RESPONSE_MAP[request["request_id"]])

    response["request_id"] = REQUESTS[1]["request_id"]

    with pytest.raises(ValueError, match="identifier mismatch"):
        adapt_ds5_report(request, response)


def _get_base_salary_exchange():
    """Load an independent official comparable salary exchange."""
    request = deepcopy(REQUESTS[2])
    response = deepcopy(RESPONSE_MAP[request["request_id"]])

    report = response["rapport"]
    line = next(
        item for item in report["lignes"]
        if item["rubrique"] == "salaire_base"
    )

    assert line["statut"] in ("conforme", "ecart")

    return request, response, report, line


def test_reject_inconsistent_monetary_status():
    """Reject a status contradicting the exact salary comparison."""
    request, response, report, line = _get_base_salary_exchange()

    old_status = line["statut"]
    new_status = "ecart" if old_status == "conforme" else "conforme"

    line["statut"] = new_status
    report["bilan"][old_status] -= 1
    report["bilan"][new_status] += 1

    with pytest.raises(ValueError):
        validate_ds5_exchange(request, response)


def test_reject_incorrect_printed_salary():
    """Reject silent modification of the original printed salary."""
    request, response, report, line = _get_base_salary_exchange()

    line["montant_imprime"] = "0.001"

    with pytest.raises(ValueError, match="printed base salary mismatch"):
        validate_ds5_exchange(request, response)


def test_reject_incorrect_monetary_difference():
    """Reject incorrect arithmetic for three-decimal references."""
    request, response, report, line = _get_base_salary_exchange()

    line["montant_convention"] = "800.000"
    line["difference"] = "999.999"

    with pytest.raises(ValueError):
        validate_ds5_exchange(request, response)


def test_reject_incompatible_salary_unit():
    """Reject comparable salary amounts expressed in incompatible units."""
    request, response, report, line = _get_base_salary_exchange()

    line["unite"] = "TND/heure"

    with pytest.raises(ValueError):
        validate_ds5_exchange(request, response)


def test_non_verifiable_difference_is_not_debt():
    """Preserve reported differences without creating salary debt."""
    request = deepcopy(REQUESTS[8])
    response = deepcopy(RESPONSE_MAP[request["request_id"]])

    result = adapt_ds5_report(request, response)

    assessment = next(
        item for item in result["line_assessments"]
        if item["rubrique"] == "salaire_base"
    )

    assert assessment["ds5_status"] == "non_verifiable"
    assert assessment["original_line"]["difference"] == "-216.913"
    assert assessment["difference_is_salary_debt"] is False
    assert assessment["eligible_for_legal_conclusion"] is False
    assert result["salary_debt"] is None


def test_sub_millime_comparison_remains_exact():
    """Compare exact amounts without inventing a rounding policy."""
    from src.track_a_legal.v1_ds5_contract import _validate_monetary_status

    report = {
        "lignes": [{
            "statut": "ecart",
            "montant_imprime": "810.000",
            "montant_convention": "810.0001",
            "difference": "0.000",
        }]
    }

    # The exact amount is below the reference despite a zero difference.
    _validate_monetary_status(report)

    # A rounded zero must not imply conformity.
    report["lignes"][0]["statut"] = "conforme"

    with pytest.raises(ValueError, match="inconsistent monetary status"):
        _validate_monetary_status(report)
