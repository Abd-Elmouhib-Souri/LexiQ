"""Permanent tests for minimized mixed documentary projections."""

import json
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
from src.track_a_legal.v1_case_analysis import analyze_case_v1
from src.track_a_legal.v1_ds3_mixed_document_projection import (
    build_ds3_mixed_document_projection,
)


def project(args, decisions):
    """Project documentary data through trusted reconstruction."""

    return build_ds3_mixed_document_projection(
        **args,
        verifier=make_reference_backend(decisions),
    )


def test_mixed_projection_coverage(mixed_inputs):
    """Preserve all required documentary counts."""

    args, decisions = mixed_inputs

    result = project(args, decisions)

    assert result["projection_version"] == (
        "ds4_ds3_mixed_document_projection.v1"
    )

    assert result["review_mode"] == "mixed"
    assert result["document_count"] == 2
    assert result["reviewed_document_count"] == 1
    assert result["unreviewed_document_count"] == 1
    assert result["original_fact_count"] == 6
    assert result["projected_fact_count"] == 4
    assert result["confirmed_fact_count"] == 1
    assert result["unconfirmed_fact_count"] == 3
    assert result["unselected_fact_count"] == 2
    assert result["all_documents_reviewed"] is False


def test_reviewed_only_projection(multi_reviewed_inputs):
    """Project verified documents without exposing review records."""

    args, decisions = deepcopy(multi_reviewed_inputs)

    for document in args["documents"]:
        document["review_mode"] = "reviewed"

    result = project(args, decisions)

    assert result["review_mode"] == "reviewed"
    assert result["document_count"] == 2
    assert result["projected_fact_count"] == 2
    assert result["confirmed_fact_count"] == 2
    assert result["unselected_fact_count"] == 4
    assert result["all_documents_reviewed"] is True


def test_unreviewed_only_projection(multi_context_inputs):
    """Project unreviewed sources without backend confirmation."""

    request, _, documents = deepcopy(multi_context_inputs)

    for document in documents:
        document["review_mode"] = "unreviewed"

    result = build_ds3_mixed_document_projection(
        request=request,
        analysis=analyze_case_v1(request),
        documents=documents,
    )

    assert result["review_mode"] == "unreviewed"
    assert result["document_count"] == 2
    assert result["projected_fact_count"] == 6
    assert result["confirmed_fact_count"] == 0
    assert result["unconfirmed_fact_count"] == 6


def test_empty_projection(multi_context_inputs):
    """Preserve explicit absence of documentary data."""

    request, _, _ = deepcopy(multi_context_inputs)

    request["document_facts"] = []

    result = build_ds3_mixed_document_projection(
        request=request,
        analysis=analyze_case_v1(request),
        documents=[],
    )

    assert result["review_mode"] == "not_provided"
    assert result["documents"] == []
    assert result["projected_fact_count"] == 0
    assert result["confirmed_fact_count"] == 0
    assert result["all_documents_reviewed"] is False


def test_exact_projection_allowlist(mixed_inputs):
    """Reject unexpected fields at every projected structure."""

    args, decisions = mixed_inputs

    result = project(args, decisions)

    assert set(result) == {
        "projection_version",
        "case_id",
        "request_id",
        "review_mode",
        "document_count",
        "reviewed_document_count",
        "unreviewed_document_count",
        "original_fact_count",
        "projected_fact_count",
        "confirmed_fact_count",
        "unconfirmed_fact_count",
        "unselected_fact_count",
        "all_documents_reviewed",
        "documents",
        "official_authenticity_confirmed",
        "lawyer_validated",
        "legal_conclusion",
    }

    for document in result["documents"]:

        assert set(document) == {
            "document_id",
            "subject_id",
            "review_mode",
            "association_status",
            "assessment_status",
            "original_fact_count",
            "projected_fact_count",
            "confirmed_fact_count",
            "unselected_fact_count",
            "documentary_facts",
            "user_confirmed",
            "confirmation_verified",
            "official_authenticity_confirmed",
            "lawyer_validated",
            "legal_conclusion",
        }

        for fact in document["documentary_facts"]:

            assert set(fact) == {
                "fact_id",
                "subject_id",
                "document_id",
                "evidence_id",
                "field_name",
                "currency",
                "citations",
                "assessment",
                "review_mode",
                "user_confirmed",
                "confirmation_verified",
                "official_authenticity_confirmed",
            }

            assert set(fact["assessment"]) == {
                "eligible_for_established_fact",
                "reasons",
            }

            assert set(fact["citations"]) == {
                "monetary_source",
                "period_start_source",
                "period_end_source",
            }

            for citation in fact["citations"].values():

                assert set(citation) == {
                    "citation_id",
                    "document_id",
                    "page",
                }


def test_no_sensitive_internal_fields(mixed_inputs):
    """Prevent disclosure of internal documentary and trust records."""

    args, decisions = mixed_inputs

    result = project(args, decisions)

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
        "ds3_response_sha256",
        "original_facts_sha256",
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

            for child in value.values():
                check(child)

        elif isinstance(value, list):

            for child in value:
                check(child)

    check(result)


def test_no_backend_identity_disclosure(mixed_inputs):
    """Ensure reviewer identifiers and digests are not exported."""

    args, decisions = mixed_inputs

    result = project(args, decisions)

    serialized = json.dumps(
        result,
        ensure_ascii=False,
        allow_nan=False,
    )

    for decision in decisions.values():

        for field in (
            "organization_id",
            "user_id",
            "review_id",
            "binding_sha256",
        ):

            assert decision[field] not in serialized


def test_confirmation_separation(mixed_inputs):
    """Keep verified and unverified facts strictly separate."""

    args, decisions = mixed_inputs

    result = project(args, decisions)

    for document in result["documents"]:

        reviewed = document["review_mode"] == "reviewed"

        assert document["user_confirmed"] is reviewed
        assert document["confirmation_verified"] is reviewed

        for fact in document["documentary_facts"]:

            assert fact["user_confirmed"] is reviewed
            assert fact["confirmation_verified"] is reviewed

            assert fact["assessment"][
                "eligible_for_established_fact"
            ] is reviewed

            assert fact["official_authenticity_confirmed"] is False


def test_projected_fact_identity_and_assessment(mixed_inputs):
    """Preserve exact fact identities and DS4 qualifications."""

    args, decisions = mixed_inputs

    result = project(args, decisions)

    original_facts = {
        fact["fact_id"]: fact
        for fact in args["request"]["document_facts"]
    }

    assessments = {
        item["fact_id"]: item
        for item in args["analysis"]["document_fact_assessments"]
    }

    projected_ids = set()

    for document in result["documents"]:

        for fact in document["documentary_facts"]:

            fact_id = fact["fact_id"]
            original = original_facts[fact_id]

            assert fact_id not in projected_ids
            projected_ids.add(fact_id)

            for field in (
                "subject_id",
                "document_id",
                "evidence_id",
                "field_name",
                "user_confirmed",
            ):
                assert fact[field] == original[field]

            assert fact["currency"] == "TND"

            assert fact["assessment"] == {
                "eligible_for_established_fact": assessments[
                    fact_id
                ]["eligible_for_established_fact"],
                "reasons": assessments[fact_id]["reasons"],
            }

    assert projected_ids == set(original_facts)


def test_citation_traceability(mixed_inputs):
    """Preserve exact citation identities and page coordinates."""

    args, decisions = mixed_inputs

    result = project(args, decisions)

    source_citations = {
        document["response"]["document_id"]: {
            citation["citation_id"]: citation
            for citation in document["response"]["citations"]
        }
        for document in args["documents"]
    }

    for document in result["documents"]:

        for fact in document["documentary_facts"]:

            for citation in fact["citations"].values():

                assert citation["document_id"] == (
                    document["document_id"]
                )

                original = source_citations[
                    document["document_id"]
                ][citation["citation_id"]]

                assert citation["page"] == original["page"]


def test_legal_safety(mixed_inputs):
    """Prevent automatic legal certification."""

    args, decisions = mixed_inputs

    result = project(args, decisions)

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


def test_projection_determinism(mixed_inputs):
    """Produce stable document and fact ordering."""

    args, decisions = deepcopy(mixed_inputs)

    expected = project(args, decisions)

    args["documents"].reverse()
    args["request"]["document_facts"].reverse()
    args["analysis"]["document_fact_assessments"].reverse()

    assert project(args, decisions) == expected


def test_projection_isolation(mixed_inputs):
    """Protect source facts and backend records from mutation."""

    args, decisions = mixed_inputs

    snapshot = deepcopy(args)
    decisions_snapshot = deepcopy(decisions)

    result = project(args, decisions)

    result["documents"][0]["documentary_facts"].clear()

    assert args == snapshot
    assert decisions == decisions_snapshot


def test_backend_verification_is_required(mixed_inputs):
    """Never project reviewed facts without backend verification."""

    args, _ = mixed_inputs

    with pytest.raises(
        ValueError,
        match="Trusted review verifier required",
    ):
        build_ds3_mixed_document_projection(**args)


@pytest.mark.parametrize(
    "scenario",
    [
        "omitted_document",
        "duplicate_document",
        "modified_reviewed_fact",
        "modified_unreviewed_fact",
        "forged_assessment",
        "transferred_confirmation",
        "foreign_reviewer",
        "backend_denied",
        "expired_session",
        "replay_rejected",
        "modified_source",
    ],
)
def test_reject_invalid_projection(mixed_inputs, scenario):
    """Require reconstruction before exposing documentary data."""

    args, decisions = deepcopy(mixed_inputs)

    reviewed = args["documents"][0]
    unreviewed = args["documents"][1]

    reviewed_id = reviewed["response"]["document_id"]
    unreviewed_id = unreviewed["response"]["document_id"]

    reviewed_fact = next(
        fact for fact in args["request"]["document_facts"]
        if fact["document_id"] == reviewed_id
    )

    unreviewed_fact = next(
        fact for fact in args["request"]["document_facts"]
        if fact["document_id"] == unreviewed_id
    )

    review_id = reviewed["review_scope"]["review_id"]

    if scenario == "omitted_document":
        args["documents"].pop()

    elif scenario == "duplicate_document":
        args["documents"].append(deepcopy(reviewed))

    elif scenario == "modified_reviewed_fact":
        reviewed_fact["value"] = "999999.000"

    elif scenario == "modified_unreviewed_fact":
        unreviewed_fact["value"] = "999999.000"

    elif scenario == "forged_assessment":

        assessment = next(
            item
            for item in args["analysis"]["document_fact_assessments"]
            if item["fact_id"] == unreviewed_fact["fact_id"]
        )

        assessment["eligible_for_established_fact"] = True

    elif scenario == "transferred_confirmation":
        unreviewed_fact["user_confirmed"] = True

    elif scenario == "foreign_reviewer":
        reviewed["review_scope"]["user_id"] = "OTHER"

    elif scenario == "backend_denied":
        decisions[review_id]["verified"] = False

    elif scenario == "expired_session":
        decisions[review_id]["session_valid"] = False

    elif scenario == "replay_rejected":
        decisions[review_id]["replay_policy_satisfied"] = False

    elif scenario == "modified_source":
        reviewed["response"]["citations"][0]["page"] += 1

    snapshot = deepcopy(args)

    with pytest.raises(ValueError):
        project(args, decisions)

    assert args == snapshot
