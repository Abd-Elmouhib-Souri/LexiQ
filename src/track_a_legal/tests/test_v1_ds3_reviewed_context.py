"""Permanent tests for trusted human-reviewed documentary contexts."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_ds2_ds3_v1_pipeline import (
    pipeline_inputs,
)
from src.track_a_legal.tests.test_v1_ds3_legal_context import (
    context_inputs,
)
from src.track_a_legal.tests.test_v1_ds3_human_review import (
    confirm_fact,
)
from src.track_a_legal.tests.test_v1_ds3_review_trust import (
    simulated_backend,
)
from src.track_a_legal.v1_case_analysis import (
    analyze_case_v1,
)
from src.track_a_legal.v1_document_fact_validation import (
    assess_document_fact,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    build_review_integrity_binding,
)
from src.track_a_legal.v1_ds3_reviewed_context import (
    build_ds3_reviewed_context,
)


@pytest.fixture
def reviewed_context_inputs(context_inputs):
    """Prepare a genuine DS4 analysis and simulated backend reference."""

    request, _, response, subject_id, links = deepcopy(
        context_inputs
    )

    originals = deepcopy(request["document_facts"])

    response["card_id"] = request["case_id"]
    response["request_id"] = request["request_id"]

    document_id = response["document_id"]

    selectable = [
        fact
        for fact in originals
        if assess_document_fact(
            confirm_fact(fact)
        )["eligible_for_established_fact"]
    ]

    assert len(originals) == 3
    assert selectable

    selected = selectable[0]

    request["document_facts"] = [
        confirm_fact(selected)
    ]

    analysis = analyze_case_v1(request)

    scope = {
        "review_id": "REVIEW-TEST-611",
        "organization_id": "ORG-TEST-611",
        "user_id": "USER-TEST-611",
        "role": "lawyer",
        "confirmed_fact_ids": [selected["fact_id"]],
        "confirm_document_link": True,
    }

    args = {
        "request": request,
        "analysis": analysis,
        "ds3_response": response,
        "subject_id": subject_id,
        "document_links": links,
        "review_scope": scope,
    }

    binding = build_review_integrity_binding(
        case_id=request["case_id"],
        request_id=request["request_id"],
        review_id=scope["review_id"],
        organization_id=scope["organization_id"],
        user_id=scope["user_id"],
        role=scope["role"],
        document_id=document_id,
        subject_id=subject_id,
        evidence_id=links[document_id],
        ds3_response=response,
        original_facts=originals,
        confirmed_fact_ids=scope["confirmed_fact_ids"],
        confirm_document_link=True,
    )

    decision = simulated_backend(binding)

    return args, binding, decision


def test_reviewed_context_reconstruction(
    reviewed_context_inputs
):
    """Reconstruct selected and unselected original facts."""

    args, binding, decision = reviewed_context_inputs
    snapshot = deepcopy(args)

    result = build_ds3_reviewed_context(
        **args,
        verifier=lambda _: deepcopy(decision),
    )

    assert result["original_fact_count"] == 3
    assert result["confirmed_fact_count"] == 1
    assert len(result["unselected_fact_ids"]) == 2

    assert len(
        result["original_context"]["documentary_facts"]
    ) == 3

    assert len(result["documentary_facts"]) == 1

    item = result["documentary_facts"][0]

    assert item["original_fact"]["user_confirmed"] is False
    assert item["reviewed_fact"]["user_confirmed"] is True
    assert item["provenance"]["user_confirmed"] is False

    assert item["reviewed_fact"] == (
        args["request"]["document_facts"][0]
    )

    assert item["assessment"][
        "eligible_for_established_fact"
    ] is True

    assert result["trust_context"]["binding"] == binding
    assert args == snapshot


def test_original_provenance_preserved(
    reviewed_context_inputs
):
    """Preserve the original document and evidence association."""

    args, _, decision = reviewed_context_inputs

    result = build_ds3_reviewed_context(
        **args,
        verifier=lambda _: deepcopy(decision),
    )

    document_id = args["ds3_response"]["document_id"]

    provenance = result["documentary_facts"][0][
        "provenance"
    ]

    assert provenance["document_id"] == document_id
    assert provenance["subject_id"] == args["subject_id"]
    assert provenance["evidence_id"] == (
        args["document_links"][document_id]
    )

    assert provenance["currency"] == "TND"

    assert result["original_context"][
        "original_ds3_response"
    ] == args["ds3_response"]


def test_human_review_legal_safety(
    reviewed_context_inputs
):
    """Keep human confirmation separate from legal certification."""

    args, _, decision = reviewed_context_inputs

    result = build_ds3_reviewed_context(
        **args,
        verifier=lambda _: deepcopy(decision),
    )

    assert result["association_status"] == (
        "human_review_verified"
    )

    assert result["assessment_status"] == (
        "pending_authenticity_verification"
    )

    assert result["reviewer_authenticated"] is True
    assert result["reviewer_authorized"] is True
    assert result["user_confirmed"] is True

    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None


@pytest.mark.parametrize(
    "scenario,error",
    [
        ("missing_verifier", "Trusted review verifier required"),
        ("foreign_analysis_case", "DS4 analysis case_id mismatch"),
        ("foreign_ds3_case", "DS3 case_id mismatch"),
        ("foreign_ds3_card", "Invalid documentary integrity binding"),
        ("foreign_ds3_request", "Invalid documentary integrity binding"),
        ("mock_ds3_response", "Inconsistent DS3 producer and mode"),
        ("unknown_subject", "Unknown documentary subject"),
        ("unknown_evidence", "Unknown documentary evidence"),
        ("missing_document_link", "Invalid reviewed document links"),
        ("extra_document_link", "Invalid reviewed document links"),
        ("missing_review_scope", "Invalid human review scope"),
        ("extra_review_scope", "Invalid human review scope"),
        ("missing_link_confirmation", "Explicit document link confirmation"),
        ("empty_selection", "Invalid confirmed fact selection"),
        ("duplicate_selection", "Duplicate confirmed fact identifier"),
        ("unknown_selection", "Unknown confirmed documentary fact"),
        ("modified_reviewed_value", "Unauthorized documentary transformation"),
        ("modified_reviewed_citation", "Unauthorized documentary transformation"),
        ("numeric_confirmation", "Unauthorized documentary transformation"),
        ("missing_assessment", "Reviewed documentary assessment coverage mismatch"),
        ("forged_assessment", "Inconsistent reviewed documentary assessment"),
        ("foreign_reviewer", "Trusted review fingerprint mismatch"),
        ("foreign_organization", "Trusted review fingerprint mismatch"),
        ("foreign_role", "Trusted review fingerprint mismatch"),
        ("foreign_review_session", "Trusted review fingerprint mismatch"),
        ("backend_denied", "Trusted review check failed"),
        ("expired_session", "Trusted review check failed"),
        ("replay_rejected", "Trusted review check failed"),
        ("modified_source_payload", "Trusted review fingerprint mismatch"),
    ],
)
def test_reject_invalid_reviewed_context(
    reviewed_context_inputs, scenario, error
):
    """Reject inconsistent documentary data and backend decisions."""

    args, _, decision = deepcopy(reviewed_context_inputs)

    r = args["request"]
    a = args["analysis"]
    d = args["ds3_response"]
    s = args["review_scope"]

    document_id = d["document_id"]

    verifier = lambda _: deepcopy(decision)

    response_fields = {
        "foreign_ds3_case": "case_id",
        "foreign_ds3_card": "card_id",
        "foreign_ds3_request": "request_id",
    }

    scope_fields = {
        "foreign_reviewer": "user_id",
        "foreign_organization": "organization_id",
        "foreign_role": "role",
        "foreign_review_session": "review_id",
    }

    backend_fields = {
        "backend_denied": "verified",
        "expired_session": "session_valid",
        "replay_rejected": "replay_policy_satisfied",
    }

    if scenario == "missing_verifier":
        verifier = None

    elif scenario == "foreign_analysis_case":
        a["case_id"] = "OTHER"

    elif scenario in response_fields:
        d[response_fields[scenario]] = "OTHER"

    elif scenario == "mock_ds3_response":
        d["mode"] = "mock"

    elif scenario == "unknown_subject":
        args["subject_id"] = "UNKNOWN"

    elif scenario == "unknown_evidence":
        args["document_links"][document_id] = "UNKNOWN"

    elif scenario == "missing_document_link":
        args["document_links"].clear()

    elif scenario == "extra_document_link":
        args["document_links"]["OTHER"] = "OTHER"

    elif scenario == "missing_review_scope":
        s.pop("review_id")

    elif scenario == "extra_review_scope":
        s["reviewer_authenticated"] = True

    elif scenario == "missing_link_confirmation":
        s["confirm_document_link"] = False

    elif scenario == "empty_selection":
        s["confirmed_fact_ids"] = []

    elif scenario == "duplicate_selection":
        s["confirmed_fact_ids"].append(
            s["confirmed_fact_ids"][0]
        )

    elif scenario == "unknown_selection":
        s["confirmed_fact_ids"] = ["UNKNOWN"]

    elif scenario == "modified_reviewed_value":
        r["document_facts"][0]["value"] = "999999.000"

    elif scenario == "modified_reviewed_citation":
        r["document_facts"][0]["citation"]["page"] = 999

    elif scenario == "numeric_confirmation":
        r["document_facts"][0]["user_confirmed"] = 1

    elif scenario == "missing_assessment":
        a["document_fact_assessments"] = []

    elif scenario == "forged_assessment":
        a["document_fact_assessments"][0][
            "eligible_for_established_fact"
        ] = False

    elif scenario in scope_fields:
        s[scope_fields[scenario]] = "OTHER"

    elif scenario in backend_fields:
        decision[backend_fields[scenario]] = False

    elif scenario == "modified_source_payload":
        d["citations"][0]["page"] += 1

    snapshot = deepcopy(args)

    with pytest.raises(ValueError, match=error):
        build_ds3_reviewed_context(
            **args,
            verifier=verifier,
        )

    assert args == snapshot


def test_reviewed_context_isolation(
    reviewed_context_inputs
):
    """Protect original data and backend records from mutation."""

    args, _, decision = reviewed_context_inputs

    snapshot = deepcopy(args)
    original_decision = deepcopy(decision)

    result = build_ds3_reviewed_context(
        **args,
        verifier=lambda _: decision,
    )

    result["original_context"]["documentary_facts"].clear()

    result["documentary_facts"][0]["original_fact"].clear()
    result["documentary_facts"][0]["reviewed_fact"].clear()

    result["trust_context"]["binding"].clear()
    result["trust_context"]["verification"].clear()

    assert args == snapshot
    assert decision == original_decision


def test_invalid_review_never_reaches_backend(
    reviewed_context_inputs
):
    """Reject unauthorized transformations before backend invocation."""

    args, _, decision = deepcopy(reviewed_context_inputs)

    args["request"]["document_facts"][0][
        "value"
    ] = "999999.000"

    calls = []

    def verifier(binding):
        calls.append(binding)
        return deepcopy(decision)

    with pytest.raises(
        ValueError,
        match="Unauthorized documentary transformation",
    ):
        build_ds3_reviewed_context(
            **args,
            verifier=verifier,
        )

    assert calls == []
