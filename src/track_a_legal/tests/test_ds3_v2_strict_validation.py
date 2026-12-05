"""Regression tests for the strict DS3 v2 boundary."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.track_a_legal.tools.ds3_v2_contract_validation import (
    validate_ds3_v2_response,
    validate_ds3_live_response,
)


# Load official versioned examples.
REPO = Path(__file__).resolve().parents[3]

EXAMPLES = json.loads(
    (
        REPO
        / "data/mock_cards"
        / "document_intelligence_requests_demo.v2.json"
    ).read_text(encoding="utf-8")
)


@pytest.fixture
def base_response():
    """Return an independent official payslip response."""

    return deepcopy(next(
        item["response"]
        for item in EXAMPLES
        if item["name"] == "01_ok_fiche_paie"
    ))


@pytest.fixture
def live_response(base_response):
    """Simulate declared LIVE metadata without authenticating the source."""

    base_response["mode"] = "live"
    base_response["computed_by"] = "document_intelligence.service"

    return base_response


# Validate every official response, including refusals and errors.
@pytest.mark.parametrize(
    "example",
    EXAMPLES,
    ids=lambda item: item["name"],
)
def test_official_contract_compatibility(example):
    response = deepcopy(example["response"])
    original = deepcopy(response)

    validate_ds3_v2_response(response)

    assert response == original


# Validate successful responses under simulated LIVE metadata.
@pytest.mark.parametrize(
    "example",
    [
        item for item in EXAMPLES
        if item["response"]["status"] == "ok"
    ],
    ids=lambda item: item["name"],
)
def test_simulated_live_compatibility(example):
    response = deepcopy(example["response"])
    response["mode"] = "live"
    response["computed_by"] = "document_intelligence.service"

    original = deepcopy(response)

    validate_ds3_live_response(response)

    assert response == original


# Reject contract and semantic inconsistencies.
@pytest.mark.parametrize(
    "changes,removed",
    [
        ({"contract_version": "ds3.v1"}, ()),
        ({}, ("contract_version",)),
        ({}, ("request_id",)),
        ({"request_id": ""}, ()),
        ({"operation": "unknown"}, ()),
        ({"operation": "extract_wage_grid"}, ()),
        ({"result": None}, ()),
        ({
            "mode": "live",
            "computed_by": "document_intelligence.mock",
        }, ()),
        ({"unknown_field": True}, ()),
        ({"document_id": None}, ()),
        ({"status": "refus"}, ()),
        ({"status": "erreur"}, ()),
        ({"citations": {}}, ()),
    ],
)
def test_rejects_invalid_contract(base_response, changes, removed):
    base_response.update(changes)

    for field in removed:
        base_response.pop(field, None)

    original = deepcopy(base_response)

    with pytest.raises(ValueError):
        validate_ds3_v2_response(base_response)

    assert base_response == original


# Reject a response linked to another case.
def test_rejects_case_mismatch(base_response):
    with pytest.raises(ValueError, match="case_id mismatch"):
        validate_ds3_v2_response(
            base_response,
            expected_case_id="different-case-id",
        )


# Reject MOCK responses at the LIVE boundary.
def test_rejects_mock_at_live_boundary(base_response):
    base_response["mode"] = "mock"
    base_response["computed_by"] = "document_intelligence.mock"

    with pytest.raises(ValueError, match="LIVE response required"):
        validate_ds3_live_response(base_response)


# Accept an explicitly matching case identifier.
def test_accepts_matching_case(live_response):
    live_response["case_id"] = "test-case-547"

    validate_ds3_live_response(
        live_response,
        expected_case_id="test-case-547",
    )


# Reject inconsistent documentary references.
@pytest.mark.parametrize(
    "scenario",
    [
        "missing_citations",
        "duplicate_citation",
        "foreign_document",
        "unknown_field_citation",
        "malformed_citation_id",
        "empty_excerpts",
    ],
)
def test_rejects_invalid_documentary_references(
    live_response,
    scenario,
):
    if scenario == "missing_citations":
        live_response["citations"] = []

    elif scenario == "duplicate_citation":
        live_response["citations"].append(
            deepcopy(live_response["citations"][0])
        )

    elif scenario == "foreign_document":
        live_response["citations"][0]["document_id"] = (
            "foreign-document"
        )

    elif scenario == "unknown_field_citation":
        live_response["result"]["fields"]["employee_name"][
            "citation_id"
        ] = "unknown"

    elif scenario == "malformed_citation_id":
        live_response["result"]["fields"]["employee_name"][
            "citation_id"
        ] = []

    elif scenario == "empty_excerpts":
        for citation in live_response["citations"]:
            citation["excerpt"] = ""

    original = deepcopy(live_response)

    with pytest.raises(ValueError):
        validate_ds3_live_response(live_response)

    assert live_response == original
