"""Permanent tests for independently verified multi-document reviews."""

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
from src.track_a_legal.tests.test_v1_ds3_human_review import (
    confirm_fact,
)
from src.track_a_legal.tests.test_v1_ds3_review_trust import (
    simulated_backend,
)
from src.track_a_legal.v1_case_analysis import analyze_case_v1
from src.track_a_legal.v1_document_fact_validation import (
    assess_document_fact,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    build_review_integrity_binding,
)
from src.track_a_legal.v1_ds3_multi_reviewed_context import (
    build_ds3_multi_reviewed_context,
)


@pytest.fixture
def multi_reviewed_inputs(multi_context_inputs):
    """Prepare independent reference decisions for two documents."""

    request, _, documents = deepcopy(multi_context_inputs)

    originals = deepcopy(request["document_facts"])

    reviewed_facts = []
    decisions = {}

    assert len(documents) == 2
    assert len(originals) == 6

    for index, document in enumerate(documents, start=1):

        response = document["response"]

        response["card_id"] = request["case_id"]
        response["request_id"] = request["request_id"]

        document_id = response["document_id"]

        local_originals = [
            fact
            for fact in originals
            if fact["document_id"] == document_id
        ]

        assert len(local_originals) == 3

        selectable = [
            fact
            for fact in local_originals
            if assess_document_fact(
                confirm_fact(fact)
            )["eligible_for_established_fact"]
        ]

        assert selectable

        selected = selectable[0]

        reviewed_facts.append(confirm_fact(selected))

        scope = {
            "review_id": f"REVIEW-TEST-614-{index}",
            "organization_id": "ORG-TEST-614",
            "user_id": f"USER-TEST-614-{index}",
            "role": "lawyer",
            "confirmed_fact_ids": [selected["fact_id"]],
            "confirm_document_link": True,
        }

        document["review_scope"] = scope

        binding = build_review_integrity_binding(
            case_id=request["case_id"],
            request_id=request["request_id"],
            review_id=scope["review_id"],
            organization_id=scope["organization_id"],
            user_id=scope["user_id"],
            role=scope["role"],
            document_id=document_id,
            subject_id=document["subject_id"],
            evidence_id=document["document_links"][document_id],
            ds3_response=response,
            original_facts=local_originals,
            confirmed_fact_ids=scope["confirmed_fact_ids"],
            confirm_document_link=True,
        )

        decisions[scope["review_id"]] = simulated_backend(
            binding
        )

    request["document_facts"] = reviewed_facts

    analysis = analyze_case_v1(request)

    return {
        "request": request,
        "analysis": analysis,
        "documents": documents,
    }, decisions


def make_reference_backend(decisions, calls=None):
    """Return stored test decisions rather than approving new inputs."""

    def verifier(binding):

        review_id = binding["review_id"]

        if calls is not None:
            calls.append(review_id)

        return deepcopy(decisions.get(review_id))

    return verifier


def test_multi_reviewed_coverage(multi_reviewed_inputs):
    """Preserve global and per-document factual coverage."""

    args, decisions = multi_reviewed_inputs

    snapshot = deepcopy(args)

    result = build_ds3_multi_reviewed_context(
        **args,
        verifier=make_reference_backend(decisions),
    )

    assert result["document_count"] == 2
    assert result["original_fact_count"] == 6
    assert result["confirmed_fact_count"] == 2
    assert result["unselected_fact_count"] == 4

    assert result["case_id"] == args["request"]["case_id"]
    assert result["request_id"] == args["request"]["request_id"]
    assert result["organization_id"] == "ORG-TEST-614"

    for context in result["documents"]:

        assert context["original_fact_count"] == 3
        assert context["confirmed_fact_count"] == 1
        assert len(context["unselected_fact_ids"]) == 2

        item = context["documentary_facts"][0]

        assert item["original_fact"]["user_confirmed"] is False
        assert item["reviewed_fact"]["user_confirmed"] is True
        assert item["provenance"]["user_confirmed"] is False

        assert item["provenance"]["document_id"] == (
            context["document_id"]
        )

    assert args == snapshot


def test_independent_backend_verifications(
    multi_reviewed_inputs
):
    """Require a separate trusted decision for each document."""

    args, decisions = multi_reviewed_inputs
    calls = []

    result = build_ds3_multi_reviewed_context(
        **args,
        verifier=make_reference_backend(decisions, calls),
    )

    assert len(calls) == 2
    assert len(set(calls)) == 2
    assert set(calls) == set(decisions)

    for context in result["documents"]:

        verification = context["trust_context"]["verification"]

        assert verification == decisions[
            context["review_scope"]["review_id"]
        ]


def test_multi_reviewed_legal_safety(
    multi_reviewed_inputs
):
    """Never equate human review with legal certification."""

    args, decisions = multi_reviewed_inputs

    result = build_ds3_multi_reviewed_context(
        **args,
        verifier=make_reference_backend(decisions),
    )

    for context in [result, *result["documents"]]:

        assert context["reviewer_authenticated"] is True
        assert context["reviewer_authorized"] is True
        assert context["user_confirmed"] is True

        assert context["official_authenticity_confirmed"] is False
        assert context["lawyer_validated"] is False
        assert context["legal_conclusion"] is None


@pytest.mark.parametrize(
    "scenario,error",
    [
        ("missing_verifier", "Trusted review verifier required"),
        ("empty_documents", "Missing reviewed documents"),
        ("foreign_analysis_case", "DS4 analysis case_id mismatch"),
        ("duplicate_document", "Duplicate reviewed document"),
        ("duplicate_review", "Duplicate human review"),
        ("foreign_organization", "Reviewed document organization mismatch"),
        ("missing_document", "Incomplete multi-reviewed documentary coverage"),
        ("missing_selected_fact", "No selected facts"),
        ("duplicate_fact", "Duplicate reviewed documentary fact"),
        ("duplicate_assessment", "Duplicate documentary assessment"),
        ("missing_assessment", "Global reviewed assessment coverage mismatch"),
        ("unconfirmed_fact", "Unconfirmed fact"),
        ("numeric_confirmation", "Unconfirmed fact"),
        ("invalid_document_structure", "Invalid reviewed document structure"),
        ("foreign_ds3_case", "DS3 case_id mismatch"),
        ("foreign_ds3_request", "Invalid documentary integrity binding"),
        ("unknown_subject", "Unknown documentary subject"),
        ("unknown_evidence", "Unknown documentary evidence"),
        ("modified_reviewed_fact", "Unauthorized documentary transformation"),
        ("foreign_reviewer", "Trusted review fingerprint mismatch"),
        ("swapped_backend_decision", "Trusted review fingerprint mismatch"),
        ("second_backend_denied", "Trusted review check failed"),
        ("expired_second_session", "Trusted review check failed"),
        ("second_replay_rejected", "Trusted review check failed"),
    ],
)
def test_reject_invalid_multi_review(
    multi_reviewed_inputs, scenario, error
):
    """Reject inconsistent global contexts and independent reviews."""

    args, decisions = deepcopy(multi_reviewed_inputs)

    r = args["request"]
    a = args["analysis"]
    d = args["documents"]

    verifier = make_reference_backend(decisions)

    if scenario == "missing_verifier":
        verifier = None

    elif scenario == "empty_documents":
        d.clear()

    elif scenario == "foreign_analysis_case":
        a["case_id"] = "OTHER"

    elif scenario == "duplicate_document":
        d.append(deepcopy(d[0]))

    elif scenario == "duplicate_review":
        d[1]["review_scope"]["review_id"] = (
            d[0]["review_scope"]["review_id"]
        )

    elif scenario == "foreign_organization":
        d[1]["review_scope"]["organization_id"] = "OTHER"

    elif scenario == "missing_document":
        d.pop()

    elif scenario == "missing_selected_fact":

        removed = r["document_facts"].pop()

        a["document_fact_assessments"] = [
            assessment
            for assessment in a["document_fact_assessments"]
            if assessment["fact_id"] != removed["fact_id"]
        ]

    elif scenario == "duplicate_fact":
        r["document_facts"].append(
            deepcopy(r["document_facts"][0])
        )

    elif scenario == "duplicate_assessment":
        a["document_fact_assessments"].append(
            deepcopy(a["document_fact_assessments"][0])
        )

    elif scenario == "missing_assessment":
        a["document_fact_assessments"].pop()

    elif scenario == "unconfirmed_fact":
        r["document_facts"][0]["user_confirmed"] = False

    elif scenario == "numeric_confirmation":
        r["document_facts"][0]["user_confirmed"] = 1

    elif scenario == "invalid_document_structure":
        d[0]["unexpected"] = True

    elif scenario == "foreign_ds3_case":
        d[1]["response"]["case_id"] = "OTHER"

    elif scenario == "foreign_ds3_request":
        d[1]["response"]["request_id"] = "OTHER"

    elif scenario == "unknown_subject":
        d[1]["subject_id"] = "UNKNOWN"

    elif scenario == "unknown_evidence":

        document_id = d[1]["response"]["document_id"]

        d[1]["document_links"][document_id] = "UNKNOWN"

    elif scenario == "modified_reviewed_fact":
        r["document_facts"][1]["value"] = "999999.000"

    elif scenario == "foreign_reviewer":
        d[1]["review_scope"]["user_id"] = "OTHER"

    elif scenario == "swapped_backend_decision":

        def verifier(binding):

            other_id = next(
                review_id
                for review_id in decisions
                if review_id != binding["review_id"]
            )

            return deepcopy(decisions[other_id])

    elif scenario in (
        "second_backend_denied",
        "expired_second_session",
        "second_replay_rejected",
    ):

        fields = {
            "second_backend_denied": "verified",
            "expired_second_session": "session_valid",
            "second_replay_rejected": "replay_policy_satisfied",
        }

        second_id = d[1]["review_scope"]["review_id"]

        decisions[second_id][fields[scenario]] = False

        verifier = make_reference_backend(decisions)

    snapshot = deepcopy(args)

    with pytest.raises(ValueError, match=error):

        build_ds3_multi_reviewed_context(
            **args,
            verifier=verifier,
        )

    assert args == snapshot


def test_global_precheck_before_backend(
    multi_reviewed_inputs
):
    """Reject inconsistent organizations before backend calls."""

    args, decisions = deepcopy(multi_reviewed_inputs)

    args["documents"][1]["review_scope"][
        "organization_id"
    ] = "OTHER"

    calls = []

    with pytest.raises(
        ValueError,
        match="Reviewed document organization mismatch",
    ):

        build_ds3_multi_reviewed_context(
            **args,
            verifier=make_reference_backend(decisions, calls),
        )

    assert calls == []


def test_multi_reviewed_isolation(
    multi_reviewed_inputs
):
    """Protect independent documents and backend reference records."""

    args, decisions = multi_reviewed_inputs

    snapshot = deepcopy(args)
    decisions_snapshot = deepcopy(decisions)

    result = build_ds3_multi_reviewed_context(
        **args,
        verifier=make_reference_backend(decisions),
    )

    second_context = deepcopy(result["documents"][1])

    result["documents"][0]["original_context"][
        "documentary_facts"
    ].clear()

    result["documents"][0]["trust_context"][
        "binding"
    ].clear()

    assert result["documents"][1] == second_context
    assert args == snapshot
    assert decisions == decisions_snapshot
