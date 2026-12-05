"""Permanent tests for DS3 review integrity bindings."""

import json
from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_ds2_ds3_v1_pipeline import (
    pipeline_inputs,
)
from src.track_a_legal.tests.test_v1_ds3_legal_context import (
    context_inputs,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
    build_review_integrity_binding,
)


@pytest.fixture
def integrity_inputs(context_inputs):
    """Prepare a synthetic DS1-correlated documentary review."""

    request, _, response, subject_id, links = deepcopy(
        context_inputs
    )

    originals = request["document_facts"]
    document_id = response["document_id"]

    # Align synthetic identifiers with the DS1 workflow.
    response["card_id"] = request["case_id"]
    response["request_id"] = request["request_id"]

    return {
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "review_id": "REVIEW-TEST-001",
        "organization_id": "ORG-TEST-001",
        "user_id": "USER-TEST-001",
        "role": "lawyer",
        "document_id": document_id,
        "subject_id": subject_id,
        "evidence_id": links[document_id],
        "ds3_response": response,
        "original_facts": originals,
        "confirmed_fact_ids": [
            originals[0]["fact_id"],
            originals[1]["fact_id"],
        ],
        "confirm_document_link": True,
    }


def test_deterministic_binding(integrity_inputs):
    """Require deterministic and correctly formatted fingerprints."""

    snapshot = deepcopy(integrity_inputs)

    result = build_review_integrity_binding(
        **integrity_inputs
    )

    assert result == build_review_integrity_binding(
        **integrity_inputs
    )

    for field in (
        "binding_sha256",
        "ds3_response_sha256",
        "original_facts_sha256",
    ):
        digest = result[field]

        assert len(digest) == 64
        assert all(c in "0123456789abcdef" for c in digest)

    assert result["original_fact_count"] == 3
    assert result["confirmed_fact_count"] == 2
    assert integrity_inputs == snapshot


def test_collection_order_normalization(integrity_inputs):
    """Normalize fact and selection ordering."""

    expected = build_review_integrity_binding(
        **integrity_inputs
    )

    changed = deepcopy(integrity_inputs)

    changed["original_facts"].reverse()
    changed["confirmed_fact_ids"].reverse()

    assert build_review_integrity_binding(
        **changed
    ) == expected


def test_canonical_json_order():
    """Normalize dictionary key order."""

    assert canonical_fingerprint(
        {"b": 2, "a": 1}
    ) == canonical_fingerprint(
        {"a": 1, "b": 2}
    )


def test_type_sensitive_fingerprint():
    """Distinguish booleans from integers."""

    assert canonical_fingerprint(
        {"confirmed": True}
    ) != canonical_fingerprint(
        {"confirmed": 1}
    )


def test_unicode_fingerprint():
    """Preserve Unicode text deterministically."""

    assert canonical_fingerprint(
        {"text": "\u0633\u0644\u0627\u0645"}
    ) == canonical_fingerprint(
        {"text": "سلام"}
    )

    assert canonical_fingerprint(
        {"text": "سلام"}
    ) != canonical_fingerprint(
        {"text": "مرحبا"}
    )


def test_no_implicit_authentication(integrity_inputs):
    """Never equate an integrity hash with authentication."""

    result = build_review_integrity_binding(
        **integrity_inputs
    )

    assert result["confirmation_origin"] == "caller_declared"
    assert result["reviewer_authenticated"] is False
    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None


@pytest.mark.parametrize(
    "scenario",
    [
        "review_id",
        "organization_id",
        "user_id",
        "role",
        "confirmed_fact_ids",
        "original_fact_value",
        "original_fact_confidence",
        "ds3_response_content",
        "case_scope",
        "request_scope",
    ],
)
def test_fingerprint_sensitivity(
    integrity_inputs, scenario
):
    """Bind each relevant input to the integrity fingerprint."""

    expected = build_review_integrity_binding(
        **integrity_inputs
    )

    changed = deepcopy(integrity_inputs)

    if scenario in (
        "review_id",
        "organization_id",
        "user_id",
        "role",
    ):
        changed[scenario] += "-OTHER"

    elif scenario == "confirmed_fact_ids":
        changed["confirmed_fact_ids"].pop()

    elif scenario == "original_fact_value":
        changed["original_facts"][0]["value"] = "999999.000"

    elif scenario == "original_fact_confidence":

        fact = changed["original_facts"][0]

        fact["confidence"] = (
            0.95 if fact["confidence"] != 0.95 else 0.96
        )

    elif scenario == "ds3_response_content":
        changed["ds3_response"]["test_marker"] = "MODIFIED"

    elif scenario == "case_scope":
        changed["case_id"] = "OTHER-CASE"
        changed["ds3_response"]["case_id"] = "OTHER-CASE"
        changed["ds3_response"]["card_id"] = "OTHER-CASE"

    elif scenario == "request_scope":
        changed["request_id"] = "OTHER-REQUEST"
        changed["ds3_response"]["request_id"] = "OTHER-REQUEST"

    result = build_review_integrity_binding(
        **changed
    )

    assert result["binding_sha256"] != (
        expected["binding_sha256"]
    )


@pytest.mark.parametrize(
    "scenario",
    [
        "missing_case",
        "missing_review",
        "missing_organization",
        "missing_user",
        "missing_role",
        "missing_link_confirmation",
        "numeric_link_confirmation",
        "foreign_ds3_case",
        "foreign_ds3_card",
        "foreign_ds3_request",
        "foreign_ds3_document",
        "foreign_fact_document",
        "foreign_fact_subject",
        "foreign_fact_evidence",
        "preconfirmed_fact",
        "empty_originals",
        "duplicate_original",
        "empty_selection",
        "duplicate_selection",
        "unknown_selection",
        "non_finite_value",
        "invalid_response_type",
        "invalid_selection_type",
    ],
)
def test_invalid_integrity_inputs(
    integrity_inputs, scenario
):
    """Reject malformed or inconsistent review scopes."""

    changed = deepcopy(integrity_inputs)

    missing_fields = {
        "missing_case": "case_id",
        "missing_review": "review_id",
        "missing_organization": "organization_id",
        "missing_user": "user_id",
        "missing_role": "role",
    }

    response_fields = {
        "foreign_ds3_case": "case_id",
        "foreign_ds3_card": "card_id",
        "foreign_ds3_request": "request_id",
        "foreign_ds3_document": "document_id",
    }

    fact_fields = {
        "foreign_fact_document": "document_id",
        "foreign_fact_subject": "subject_id",
        "foreign_fact_evidence": "evidence_id",
    }

    if scenario in missing_fields:
        changed[missing_fields[scenario]] = ""

    elif scenario in response_fields:
        changed["ds3_response"][
            response_fields[scenario]
        ] = "OTHER"

    elif scenario in fact_fields:
        changed["original_facts"][0][
            fact_fields[scenario]
        ] = "OTHER"

    elif scenario == "missing_link_confirmation":
        changed["confirm_document_link"] = False

    elif scenario == "numeric_link_confirmation":
        changed["confirm_document_link"] = 1

    elif scenario == "preconfirmed_fact":
        changed["original_facts"][0]["user_confirmed"] = True

    elif scenario == "empty_originals":
        changed["original_facts"] = []

    elif scenario == "duplicate_original":
        changed["original_facts"].append(
            deepcopy(changed["original_facts"][0])
        )

    elif scenario == "empty_selection":
        changed["confirmed_fact_ids"] = []

    elif scenario == "duplicate_selection":
        changed["confirmed_fact_ids"].append(
            changed["confirmed_fact_ids"][0]
        )

    elif scenario == "unknown_selection":
        changed["confirmed_fact_ids"] = ["UNKNOWN"]

    elif scenario == "non_finite_value":
        changed["original_facts"][0]["confidence"] = float("nan")

    elif scenario == "invalid_response_type":
        changed["ds3_response"] = []

    elif scenario == "invalid_selection_type":
        changed["confirmed_fact_ids"] = "INVALID"

    # Preserve snapshots even for non-finite rejection cases.
    snapshot = json.dumps(changed, sort_keys=True)

    with pytest.raises(ValueError):
        build_review_integrity_binding(**changed)

    assert json.dumps(
        changed, sort_keys=True
    ) == snapshot


def test_binding_output_isolation(integrity_inputs):
    """Protect source selections from output mutation."""

    snapshot = deepcopy(integrity_inputs)

    result = build_review_integrity_binding(
        **integrity_inputs
    )

    result["confirmed_fact_ids"].clear()

    assert integrity_inputs == snapshot
