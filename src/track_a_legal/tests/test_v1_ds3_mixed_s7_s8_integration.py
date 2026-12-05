"""Permanent integration tests for mixed documentary S7/S8 reports."""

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
from src.track_a_legal.tests.test_v1_ds3_mixed_document_context import (
    mixed_inputs,
)
from src.track_a_legal.tests.test_v1_ds5_s7_s8_integration import (
    REQUESTS,
    RESPONSE_MAP,
    assert_legal_safety,
)
from src.track_a_legal.v1_case_analysis import analyze_case_v1
from src.track_a_legal.v1_legal_deliverables_s7 import (
    generate_legal_deliverables_s7,
)
from src.track_a_legal.v1_legal_report_s8 import (
    generate_legal_report_s8,
)
from src.track_a_legal.v1_ds3_mixed_document_projection import (
    build_ds3_mixed_document_projection,
)


def generate_reports(args, decisions, ds5_exchanges=None):
    """Generate both reports using the same original sources."""

    calls = []

    verifier = make_reference_backend(decisions, calls)

    s7 = generate_legal_deliverables_s7(
        args["analysis"],
        ds3_request=args["request"],
        ds3_mixed_documents=args["documents"],
        ds3_review_verifier=verifier,
        ds5_exchanges=ds5_exchanges,
    )

    s8 = generate_legal_report_s8(
        args["request"],
        args["analysis"],
        s7,
        ds3_mixed_documents=args["documents"],
        ds3_review_verifier=verifier,
    )

    return s7, s8, calls


def test_mixed_s7_s8_integration(mixed_inputs):
    """Preserve mixed documentary coverage across both reports."""

    args, decisions = mixed_inputs

    snapshot = deepcopy(args)

    s7, s8, calls = generate_reports(args, decisions)

    expected = build_ds3_mixed_document_projection(
        **args,
        verifier=make_reference_backend(decisions),
    )

    assert s7["ds3_document_context"] == expected
    assert s8["ds3_document_context"] == expected

    assert expected["review_mode"] == "mixed"
    assert expected["document_count"] == 2
    assert expected["original_fact_count"] == 6
    assert expected["projected_fact_count"] == 4
    assert expected["confirmed_fact_count"] == 1
    assert expected["unconfirmed_fact_count"] == 3
    assert expected["unselected_fact_count"] == 2

    assert len(s7["sections"]) == 5
    assert len(s8["sections"]) == 10

    assert len(calls) == 2
    assert calls[0] == calls[1]

    assert args == snapshot


def test_reviewed_only_reports(multi_reviewed_inputs):
    """Verify every reviewed document independently in S7 and S8."""

    args, decisions = deepcopy(multi_reviewed_inputs)

    for document in args["documents"]:
        document["review_mode"] = "reviewed"

    s7, s8, calls = generate_reports(args, decisions)

    projection = s8["ds3_document_context"]

    assert projection == s7["ds3_document_context"]
    assert projection["review_mode"] == "reviewed"
    assert projection["document_count"] == 2
    assert projection["confirmed_fact_count"] == 2
    assert projection["all_documents_reviewed"] is True

    assert len(calls) == 4

    for review_id in decisions:
        assert calls.count(review_id) == 2


@pytest.mark.parametrize("mode", ["unreviewed", "not_provided"])
def test_reports_without_backend(multi_context_inputs, mode):
    """Allow non-reviewed modes without backend authentication."""

    request, _, documents = deepcopy(multi_context_inputs)

    if mode == "not_provided":

        documents = []
        request["document_facts"] = []

    else:

        for document in documents:
            document["review_mode"] = "unreviewed"

    analysis = analyze_case_v1(request)

    s7 = generate_legal_deliverables_s7(
        analysis,
        ds3_request=request,
        ds3_mixed_documents=documents,
    )

    s8 = generate_legal_report_s8(
        request,
        analysis,
        s7,
        ds3_mixed_documents=documents,
    )

    assert s7["ds3_document_context"] == (
        s8["ds3_document_context"]
    )

    projection = s8["ds3_document_context"]

    assert projection["review_mode"] == mode
    assert projection["confirmed_fact_count"] == 0
    assert projection["all_documents_reviewed"] is False


def test_ds3_ds5_coexistence(mixed_inputs):
    """Preserve independent documentary and salary contexts."""

    args, decisions = mixed_inputs

    exchanges = [
        {
            "case_id": args["request"]["case_id"],
            "request": deepcopy(request),
            "response": deepcopy(
                RESPONSE_MAP[request["request_id"]]
            ),
        }
        for request in REQUESTS
    ]

    assert len(exchanges) == 9

    s7, s8, _ = generate_reports(
        args,
        decisions,
        ds5_exchanges=exchanges,
    )

    assert s7["ds3_document_context"] == (
        s8["ds3_document_context"]
    )

    assert s7["ds5_salary_context"] == (
        s8["ds5_salary_context"]
    )

    assert len(
        s8["ds5_salary_context"]["salary_assessments"]
    ) == 9

    assert len(s7["sections"]) == 5
    assert len(s8["sections"]) == 10

    assert_legal_safety(s7)
    assert_legal_safety(s8)


def test_historical_sections_preserved(mixed_inputs):
    """Keep historical report sections unchanged."""

    args, decisions = mixed_inputs

    baseline_s7 = generate_legal_deliverables_s7(
        args["analysis"]
    )

    baseline_s8 = generate_legal_report_s8(
        args["request"],
        args["analysis"],
        baseline_s7,
    )

    s7, s8, _ = generate_reports(args, decisions)

    assert s7["sections"] == baseline_s7["sections"]
    assert s8["sections"] == baseline_s8["sections"]


def test_projection_minimization_in_reports(mixed_inputs):
    """Prevent sensitive internal fields in documentary projections."""

    args, decisions = mixed_inputs

    s7, s8, _ = generate_reports(args, decisions)

    forbidden = {
        "original_context",
        "original_ds3_response",
        "original_document_links",
        "original_fact",
        "reviewed_fact",
        "review_scope",
        "trust_context",
        "verification",
        "binding",
        "binding_sha256",
        "verification_sha256",
        "organization_id",
        "user_id",
        "review_id",
        "role",
        "exact_excerpt",
        "bbox",
        "value",
        "confidence",
        "provenance",
        "period",
        "unselected_fact_ids",
    }

    def check(value):

        if isinstance(value, dict):

            assert not forbidden.intersection(value)

            for item in value.values():
                check(item)

        elif isinstance(value, list):

            for item in value:
                check(item)

    check(s7["ds3_document_context"])
    check(s8["ds3_document_context"])


@pytest.mark.parametrize(
    "scenario",
    [
        "conflicting_modes",
        "missing_request",
        "missing_documents",
        "unexpected_verifier",
        "missing_verifier",
        "omitted_document",
        "modified_reviewed_fact",
        "modified_source",
        "backend_denied",
    ],
)
def test_s7_reject_invalid_inputs(mixed_inputs, scenario):
    """Reject inconsistent documentary integration inputs in S7."""

    args, decisions = deepcopy(mixed_inputs)

    kwargs = {
        "ds3_request": args["request"],
        "ds3_mixed_documents": args["documents"],
        "ds3_review_verifier": make_reference_backend(decisions),
    }

    reviewed = args["documents"][0]

    if scenario == "conflicting_modes":
        kwargs["ds3_documents"] = []

    elif scenario == "missing_request":
        kwargs.pop("ds3_request")

    elif scenario == "missing_documents":
        kwargs.pop("ds3_mixed_documents")

    elif scenario == "unexpected_verifier":
        kwargs.pop("ds3_request")
        kwargs.pop("ds3_mixed_documents")

    elif scenario == "missing_verifier":
        kwargs.pop("ds3_review_verifier")

    elif scenario == "omitted_document":
        args["documents"].pop()

    elif scenario == "modified_reviewed_fact":

        fact = next(
            item
            for item in args["request"]["document_facts"]
            if item["user_confirmed"] is True
        )

        fact["value"] = "999999.000"

    elif scenario == "modified_source":
        reviewed["response"]["citations"][0]["page"] += 1

    elif scenario == "backend_denied":
        review_id = reviewed["review_scope"]["review_id"]
        decisions[review_id]["verified"] = False

    with pytest.raises(ValueError):

        generate_legal_deliverables_s7(
            args["analysis"],
            **kwargs,
        )


@pytest.mark.parametrize(
    "scenario",
    [
        "wrong_projection_version",
        "modified_case",
        "modified_request",
        "modified_mode",
        "modified_document_count",
        "modified_original_count",
        "modified_confirmed_count",
        "modified_unselected_count",
        "omitted_document",
        "omitted_fact",
        "modified_fact_id",
        "modified_citation_page",
        "modified_citation_id",
        "modified_subject",
        "modified_evidence",
        "forged_assessment",
        "transferred_confirmation",
        "numeric_confirmation",
        "injected_sensitive_data",
        "injected_authenticity",
        "injected_legal_conclusion",
        "invalid_projection_type",
    ],
)
def test_s8_reject_falsified_projection(
    mixed_inputs, scenario
):
    """Reject falsified S7 projections through reconstruction."""

    args, decisions = mixed_inputs

    verifier = make_reference_backend(decisions)

    s7 = generate_legal_deliverables_s7(
        args["analysis"],
        ds3_request=args["request"],
        ds3_mixed_documents=args["documents"],
        ds3_review_verifier=verifier,
    )

    projection = s7["ds3_document_context"]

    unreviewed = next(
        document
        for document in projection["documents"]
        if document["review_mode"] == "unreviewed"
    )

    fact = unreviewed["documentary_facts"][0]
    citation = fact["citations"]["monetary_source"]

    if scenario == "wrong_projection_version":
        projection["projection_version"] = "v999"

    elif scenario == "modified_case":
        projection["case_id"] = "OTHER"

    elif scenario == "modified_request":
        projection["request_id"] = "OTHER"

    elif scenario == "modified_mode":
        projection["review_mode"] = "reviewed"

    elif scenario == "modified_document_count":
        projection["document_count"] += 1

    elif scenario == "modified_original_count":
        projection["original_fact_count"] += 1

    elif scenario == "modified_confirmed_count":
        projection["confirmed_fact_count"] += 1

    elif scenario == "modified_unselected_count":
        projection["unselected_fact_count"] = 0

    elif scenario == "omitted_document":
        projection["documents"].pop()

    elif scenario == "omitted_fact":
        unreviewed["documentary_facts"].pop()

    elif scenario == "modified_fact_id":
        fact["fact_id"] = "OTHER"

    elif scenario == "modified_citation_page":
        citation["page"] += 1

    elif scenario == "modified_citation_id":
        citation["citation_id"] = "OTHER"

    elif scenario == "modified_subject":
        fact["subject_id"] = "OTHER"

    elif scenario == "modified_evidence":
        fact["evidence_id"] = "OTHER"

    elif scenario == "forged_assessment":
        fact["assessment"]["eligible_for_established_fact"] = True

    elif scenario == "transferred_confirmation":
        fact["user_confirmed"] = True

    elif scenario == "numeric_confirmation":
        fact["user_confirmed"] = 0

    elif scenario == "injected_sensitive_data":
        fact["value"] = "999999.000"

    elif scenario == "injected_authenticity":
        projection["official_authenticity_confirmed"] = True

    elif scenario == "injected_legal_conclusion":
        projection["legal_conclusion"] = "Unauthorized"

    elif scenario == "invalid_projection_type":
        s7["ds3_document_context"] = []

    snapshot = deepcopy(s7)

    with pytest.raises(ValueError):

        generate_legal_report_s8(
            args["request"],
            args["analysis"],
            s7,
            ds3_mixed_documents=args["documents"],
            ds3_review_verifier=verifier,
        )

    assert s7 == snapshot


@pytest.mark.parametrize(
    "scenario",
    [
        "missing_projection",
        "missing_sources",
        "conflicting_modes",
        "unexpected_verifier",
        "missing_verifier",
        "backend_denied",
        "expired_session",
        "replay_rejected",
        "modified_source",
    ],
)
def test_s8_requires_independent_verification(
    mixed_inputs, scenario
):
    """Require valid original sources and backend decisions in S8."""

    args, decisions = deepcopy(mixed_inputs)

    verifier = make_reference_backend(decisions)

    s7 = generate_legal_deliverables_s7(
        args["analysis"],
        ds3_request=args["request"],
        ds3_mixed_documents=args["documents"],
        ds3_review_verifier=verifier,
    )

    kwargs = {
        "ds3_mixed_documents": args["documents"],
        "ds3_review_verifier": verifier,
    }

    reviewed = args["documents"][0]
    review_id = reviewed["review_scope"]["review_id"]

    if scenario == "missing_projection":
        s7.pop("ds3_document_context")

    elif scenario == "missing_sources":
        kwargs.clear()

    elif scenario == "conflicting_modes":
        kwargs["ds3_documents"] = []

    elif scenario == "unexpected_verifier":
        kwargs.pop("ds3_mixed_documents")
        s7.pop("ds3_document_context")

    elif scenario == "missing_verifier":
        kwargs.pop("ds3_review_verifier")

    elif scenario == "backend_denied":
        decisions[review_id]["verified"] = False

    elif scenario == "expired_session":
        decisions[review_id]["session_valid"] = False

    elif scenario == "replay_rejected":
        decisions[review_id]["replay_policy_satisfied"] = False

    elif scenario == "modified_source":
        reviewed["response"]["citations"][0]["page"] += 1

    with pytest.raises(ValueError):

        generate_legal_report_s8(
            args["request"],
            args["analysis"],
            s7,
            **kwargs,
        )


def test_s7_s8_projection_isolation(mixed_inputs):
    """Prevent S8 output mutation from affecting S7 or sources."""

    args, decisions = mixed_inputs

    original_args = deepcopy(args)
    original_decisions = deepcopy(decisions)

    s7, s8, _ = generate_reports(args, decisions)

    original_s7 = deepcopy(s7)

    s8["ds3_document_context"]["documents"].clear()

    assert s7 == original_s7
    assert args == original_args
    assert decisions == original_decisions
