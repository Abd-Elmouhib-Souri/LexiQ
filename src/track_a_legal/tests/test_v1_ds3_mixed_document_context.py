"""Permanent qualification of unified DS3 documentary modes."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_ds2_ds3_v1_pipeline import (
    pipeline_inputs,
)
from src.track_a_legal.tests.test_v1_ds3_legal_context import (
    context_inputs,
)
from src.track_a_legal.tests.test_v1_ds3_multi_document_context import (
    multi_context_inputs,
)
from src.track_a_legal.tests.test_v1_ds3_multi_reviewed_context import (
    multi_reviewed_inputs,
    make_reference_backend,
)
from src.track_a_legal.v1_case_analysis import analyze_case_v1
from src.track_a_legal.v1_ds3_mixed_document_context import (
    build_ds3_mixed_document_context,
)


@pytest.fixture
def mixed_inputs(multi_context_inputs, multi_reviewed_inputs):
    """Combine one reviewed and one unreviewed document."""

    original_request, _, original_documents = deepcopy(
        multi_context_inputs
    )

    reviewed_args, decisions = deepcopy(
        multi_reviewed_inputs
    )

    reviewed = reviewed_args["documents"][0]
    unreviewed = original_documents[1]

    reviewed["review_mode"] = "reviewed"
    unreviewed["review_mode"] = "unreviewed"

    reviewed_id = reviewed["response"]["document_id"]
    unreviewed_id = unreviewed["response"]["document_id"]

    request = deepcopy(reviewed_args["request"])

    request["document_facts"] = [
        fact
        for fact in reviewed_args["request"]["document_facts"]
        if fact["document_id"] == reviewed_id
    ] + [
        fact
        for fact in original_request["document_facts"]
        if fact["document_id"] == unreviewed_id
    ]

    analysis = analyze_case_v1(request)

    return {
        "request": request,
        "analysis": analysis,
        "documents": [reviewed, unreviewed],
    }, decisions


def test_mixed_document_coverage(mixed_inputs):
    """Preserve original facts and separate review modes."""

    args, decisions = mixed_inputs
    snapshot = deepcopy(args)

    calls = []

    result = build_ds3_mixed_document_context(
        **args,
        verifier=make_reference_backend(decisions, calls),
    )

    assert result["review_mode"] == "mixed"
    assert result["document_count"] == 2
    assert result["reviewed_document_count"] == 1
    assert result["unreviewed_document_count"] == 1

    assert result["original_fact_count"] == 6
    assert result["confirmed_fact_count"] == 1
    assert result["unconfirmed_fact_count"] == 3
    assert result["unselected_fact_count"] == 2

    assert result["all_documents_reviewed"] is False
    assert len(calls) == 1
    assert args == snapshot


def test_confirmation_is_not_transferred(mixed_inputs):
    """Never promote unreviewed documents to confirmed status."""

    args, decisions = mixed_inputs

    result = build_ds3_mixed_document_context(
        **args,
        verifier=make_reference_backend(decisions),
    )

    reviewed = result["reviewed_context"]
    unreviewed = result["unreviewed_context"]

    assert reviewed["user_confirmed"] is True
    assert unreviewed["user_confirmed"] is False

    for document in unreviewed["documents"]:

        assert document["user_confirmed"] is False

        for item in document["documentary_facts"]:

            assert item["fact"]["user_confirmed"] is False

            assert item["assessment"][
                "eligible_for_established_fact"
            ] is False

            assert item["provenance"]["user_confirmed"] is False


def test_reviewed_only_mode(multi_reviewed_inputs):
    """Support independently reviewed documents only."""

    args, decisions = deepcopy(multi_reviewed_inputs)

    for document in args["documents"]:
        document["review_mode"] = "reviewed"

    result = build_ds3_mixed_document_context(
        **args,
        verifier=make_reference_backend(decisions),
    )

    assert result["review_mode"] == "reviewed"
    assert result["document_count"] == 2
    assert result["reviewed_document_count"] == 2
    assert result["unreviewed_document_count"] == 0

    assert result["original_fact_count"] == 6
    assert result["confirmed_fact_count"] == 2
    assert result["unconfirmed_fact_count"] == 0
    assert result["unselected_fact_count"] == 4

    assert result["unreviewed_context"] is None
    assert result["all_documents_reviewed"] is True


def test_unreviewed_only_mode(multi_context_inputs):
    """Support unreviewed documents without a trusted verifier."""

    request, _, documents = deepcopy(multi_context_inputs)

    for document in documents:
        document["review_mode"] = "unreviewed"

    result = build_ds3_mixed_document_context(
        request=request,
        analysis=analyze_case_v1(request),
        documents=documents,
    )

    assert result["review_mode"] == "unreviewed"
    assert result["document_count"] == 2
    assert result["reviewed_document_count"] == 0

    assert result["original_fact_count"] == 6
    assert result["confirmed_fact_count"] == 0
    assert result["unconfirmed_fact_count"] == 6
    assert result["unselected_fact_count"] == 0

    assert result["reviewed_context"] is None
    assert result["all_documents_reviewed"] is False


def test_not_provided_mode(multi_context_inputs):
    """Represent an empty documentary context explicitly."""

    request, _, _ = deepcopy(multi_context_inputs)

    request["document_facts"] = []

    result = build_ds3_mixed_document_context(
        request=request,
        analysis=analyze_case_v1(request),
        documents=[],
    )

    assert result["review_mode"] == "not_provided"

    for field in (
        "document_count",
        "reviewed_document_count",
        "unreviewed_document_count",
        "original_fact_count",
        "confirmed_fact_count",
        "unconfirmed_fact_count",
        "unselected_fact_count",
    ):
        assert result[field] == 0

    assert result["reviewed_context"] is None
    assert result["unreviewed_context"] is None
    assert result["all_documents_reviewed"] is False


def test_mixed_legal_safety(mixed_inputs):
    """Preserve legal safety throughout the internal context."""

    args, decisions = mixed_inputs

    result = build_ds3_mixed_document_context(
        **args,
        verifier=make_reference_backend(decisions),
    )

    def check(value):

        if isinstance(value, dict):

            for key, item in value.items():

                if key in (
                    "official_authenticity_confirmed",
                    "lawyer_validated",
                ):
                    assert item is False

                elif key == "legal_conclusion":
                    assert item is None

                check(item)

        elif isinstance(value, list):

            for item in value:
                check(item)

    check(result)


@pytest.mark.parametrize(
    "scenario",
    [
        "missing_verifier",
        "foreign_analysis_case",
        "invalid_collection",
        "invalid_document",
        "missing_review_mode",
        "unknown_review_mode",
        "missing_review_scope",
        "extra_review_scope",
        "duplicate_document",
        "duplicate_fact",
        "duplicate_assessment",
        "missing_assessment",
        "missing_document",
        "empty_documents_with_facts",
        "unconfirmed_in_reviewed",
        "confirmed_in_unreviewed",
        "numeric_confirmation",
        "modified_reviewed_value",
        "modified_unreviewed_value",
        "foreign_reviewed_case",
        "foreign_unreviewed_case",
        "unknown_reviewed_subject",
        "unknown_unreviewed_evidence",
        "backend_denied",
        "expired_session",
        "replay_rejected",
        "foreign_reviewer",
    ],
)
def test_reject_invalid_mixed_context(
    mixed_inputs, scenario
):
    """Reject omissions, mode changes and untrusted confirmations."""

    args, decisions = deepcopy(mixed_inputs)

    request = args["request"]
    analysis = args["analysis"]
    documents = args["documents"]

    reviewed = documents[0]
    unreviewed = documents[1]

    reviewed_id = reviewed["response"]["document_id"]
    unreviewed_id = unreviewed["response"]["document_id"]

    reviewed_fact = next(
        fact for fact in request["document_facts"]
        if fact["document_id"] == reviewed_id
    )

    unreviewed_fact = next(
        fact for fact in request["document_facts"]
        if fact["document_id"] == unreviewed_id
    )

    review_id = reviewed["review_scope"]["review_id"]

    verifier = make_reference_backend(decisions)

    if scenario == "missing_verifier":
        verifier = None

    elif scenario == "foreign_analysis_case":
        analysis["case_id"] = "OTHER"

    elif scenario == "invalid_collection":
        args["documents"] = {}

    elif scenario == "invalid_document":
        documents[0] = None

    elif scenario == "missing_review_mode":
        reviewed.pop("review_mode")

    elif scenario == "unknown_review_mode":
        reviewed["review_mode"] = "UNKNOWN"

    elif scenario == "missing_review_scope":
        reviewed.pop("review_scope")

    elif scenario == "extra_review_scope":
        unreviewed["review_scope"] = deepcopy(
            reviewed["review_scope"]
        )

    elif scenario == "duplicate_document":
        documents.append(deepcopy(reviewed))

    elif scenario == "duplicate_fact":
        request["document_facts"].append(
            deepcopy(reviewed_fact)
        )

    elif scenario == "duplicate_assessment":
        analysis["document_fact_assessments"].append(
            deepcopy(analysis["document_fact_assessments"][0])
        )

    elif scenario == "missing_assessment":
        analysis["document_fact_assessments"].pop()

    elif scenario == "missing_document":
        documents.pop()

    elif scenario == "empty_documents_with_facts":
        documents.clear()

    elif scenario == "unconfirmed_in_reviewed":
        reviewed_fact["user_confirmed"] = False

    elif scenario == "confirmed_in_unreviewed":
        unreviewed_fact["user_confirmed"] = True

    elif scenario == "numeric_confirmation":
        unreviewed_fact["user_confirmed"] = 0

    elif scenario == "modified_reviewed_value":
        reviewed_fact["value"] = "999999.000"

    elif scenario == "modified_unreviewed_value":
        unreviewed_fact["value"] = "999999.000"

    elif scenario == "foreign_reviewed_case":
        reviewed["response"]["case_id"] = "OTHER"

    elif scenario == "foreign_unreviewed_case":
        unreviewed["response"]["case_id"] = "OTHER"

    elif scenario == "unknown_reviewed_subject":
        reviewed["subject_id"] = "UNKNOWN"

    elif scenario == "unknown_unreviewed_evidence":
        unreviewed["document_links"][unreviewed_id] = "UNKNOWN"

    elif scenario == "backend_denied":
        decisions[review_id]["verified"] = False

    elif scenario == "expired_session":
        decisions[review_id]["session_valid"] = False

    elif scenario == "replay_rejected":
        decisions[review_id]["replay_policy_satisfied"] = False

    elif scenario == "foreign_reviewer":
        reviewed["review_scope"]["user_id"] = "OTHER"

    snapshot = deepcopy(args)

    with pytest.raises(ValueError):

        build_ds3_mixed_document_context(
            **args,
            verifier=verifier,
        )

    assert args == snapshot


def test_unreviewed_precheck_before_backend(mixed_inputs):
    """Reject invalid unreviewed data before backend verification."""

    args, decisions = deepcopy(mixed_inputs)

    unreviewed = args["documents"][1]
    document_id = unreviewed["response"]["document_id"]

    unreviewed["document_links"][document_id] = "UNKNOWN"

    calls = []

    with pytest.raises(ValueError):

        build_ds3_mixed_document_context(
            **args,
            verifier=make_reference_backend(decisions, calls),
        )

    assert calls == []


def test_mixed_context_isolation(mixed_inputs):
    """Protect independent contexts, input data and backend records."""

    args, decisions = mixed_inputs

    snapshot = deepcopy(args)
    decisions_snapshot = deepcopy(decisions)

    result = build_ds3_mixed_document_context(
        **args,
        verifier=make_reference_backend(decisions),
    )

    unreviewed_snapshot = deepcopy(
        result["unreviewed_context"]
    )

    result["reviewed_context"]["documents"].clear()

    assert result["unreviewed_context"] == unreviewed_snapshot
    assert args == snapshot
    assert decisions == decisions_snapshot


def test_document_order_independence(mixed_inputs):
    """Preserve the same mode and coverage after input reordering."""

    args, decisions = deepcopy(mixed_inputs)

    verifier = make_reference_backend(decisions)

    expected = build_ds3_mixed_document_context(
        **args,
        verifier=verifier,
    )

    args["documents"].reverse()

    assert build_ds3_mixed_document_context(
        **args,
        verifier=verifier,
    ) == expected
