"""Permanent qualification of mandatory E2E preflight ordering."""

from copy import deepcopy

import pytest

import src.track_a_legal.v1_e2e_orchestrator as orchestration

from src.track_a_legal.tests.test_v1_e2e_live_pipeline import (
    live_inputs,
    retrieval_inputs,
    e2e_inputs,
    mixed_inputs,
    multi_reviewed_inputs,
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
    make_orchestrator,
)


def execute(orchestrator, inputs, mode):
    """Execute either supported orchestration path."""

    arguments = deepcopy(inputs)

    if mode == "prepared":

        arguments.pop("ds2_request")

        return orchestrator.run(**arguments)

    return orchestrator.run_live(**arguments)


@pytest.mark.parametrize(
    "mode",
    ["prepared", "live"],
)
@pytest.mark.parametrize(
    "scenario",
    [
        "modified_documentary_fact",
        "foreign_document",
        "unknown_subject",
        "unknown_evidence",
        "false_confirmation",
        "denied_review",
        "expired_review",
        "invalid_salary_contract",
        "salary_request_mismatch",
    ],
)
def test_invalid_business_sources_block_execution(
    live_inputs, monkeypatch, mode, scenario
):
    """Reject invalid business sources before retrieval or analysis."""

    inputs, manifest, reviews, response = deepcopy(
        live_inputs
    )

    documents = inputs["ds3_documents"]
    exchanges = inputs["ds5_exchanges"]
    facts = inputs["request"]["document_facts"]

    reviewed = next(
        document
        for document in documents
        if document["review_mode"] == "reviewed"
    )

    review_id = reviewed["review_scope"]["review_id"]

    if scenario == "modified_documentary_fact":

        facts[0]["value"] = "999999.000"

    elif scenario == "foreign_document":

        documents[0]["response"]["case_id"] = "OTHER"

    elif scenario == "unknown_subject":

        documents[0]["subject_id"] = "UNKNOWN"

    elif scenario == "unknown_evidence":

        facts[0]["evidence_id"] = "UNKNOWN"

    elif scenario == "false_confirmation":

        fact = next(
            item
            for item in facts
            if item["user_confirmed"] is False
        )

        fact["user_confirmed"] = True

    elif scenario == "denied_review":

        reviews[review_id]["verified"] = False

    elif scenario == "expired_review":

        reviews[review_id]["session_valid"] = False

    elif scenario == "invalid_salary_contract":

        exchanges[0]["response"]["contract_version"] = (
            "INVALID"
        )

    elif scenario == "salary_request_mismatch":

        exchanges[0]["response"]["request_id"] = "OTHER"

    calls = []

    def forbidden_analysis(*args, **kwargs):

        calls.append("analysis")

        raise AssertionError(
            "Analysis reached after invalid business preflight."
        )

    def forbidden_s7(*args, **kwargs):

        calls.append("s7")

        raise AssertionError(
            "S7 reached after invalid business preflight."
        )

    def forbidden_s8(*args, **kwargs):

        calls.append("s8")

        raise AssertionError(
            "S8 reached after invalid business preflight."
        )

    monkeypatch.setattr(
        orchestration,
        "analyze_case_v1",
        forbidden_analysis,
    )

    monkeypatch.setattr(
        orchestration,
        "generate_legal_deliverables_s7",
        forbidden_s7,
    )

    monkeypatch.setattr(
        orchestration,
        "generate_legal_report_s8",
        forbidden_s8,
    )

    orchestrator = make_orchestrator(
        manifest,
        reviews,
        response,
        calls,
    )

    snapshot = deepcopy(inputs)

    with pytest.raises(ValueError):

        execute(orchestrator, inputs, mode)

    # Only the authorization boundary may have been reached.
    assert calls == ["manifest"]

    assert inputs == snapshot


@pytest.mark.parametrize(
    "mode",
    ["prepared", "live"],
)
def test_exact_execution_order(
    live_inputs, monkeypatch, mode
):
    """Verify the actual order of all orchestration boundaries."""

    inputs, manifest, reviews, response = live_inputs

    calls = []

    components = {
        "validate_e2e_preflight": "preflight",
        "analyze_case_v1": "analysis",
        "generate_legal_deliverables_s7": "s7",
        "generate_legal_report_s8": "s8",
    }

    def observed_component(original, label):

        def wrapped(*args, **kwargs):

            calls.append(label)

            return original(*args, **kwargs)

        return wrapped

    for name, label in components.items():

        original = getattr(orchestration, name)

        monkeypatch.setattr(
            orchestration,
            name,
            observed_component(original, label),
        )

    orchestrator = make_orchestrator(
        manifest,
        reviews,
        response,
        calls,
    )

    result = execute(
        orchestrator,
        inputs,
        mode,
    )

    expected = ["manifest", "preflight", "correlation"]

    if mode == "live":
        expected.append("authorization")
        expected.append("ds2")

    expected.extend(["analysis", "s7", "s8"])

    assert calls == expected

    context = result["business_preflight_context"]

    assert context["preflight_validated"] is True
    assert context["ds3_document_count"] == 2
    assert context["ds5_exchange_count"] == 9


@pytest.mark.parametrize(
    "mode",
    ["prepared", "live"],
)
@pytest.mark.parametrize(
    "scenario",
    [
        "missing_assessments",
        "omitted_assessment",
        "modified_assessment",
        "duplicated_assessment",
        "reversed_assessments",
    ],
)
def test_modified_analysis_assessments_block_reports(
    live_inputs, monkeypatch, mode, scenario
):
    """Reject analysis results inconsistent with preflight."""

    inputs, manifest, reviews, response = live_inputs

    original_engine = orchestration.analyze_case_v1

    report_calls = []

    def defective_engine(*args, **kwargs):

        result = original_engine(*args, **kwargs)

        assessments = result[
            "document_fact_assessments"
        ]

        if scenario == "missing_assessments":

            result.pop("document_fact_assessments")

        elif scenario == "omitted_assessment":

            assessments.pop()

        elif scenario == "modified_assessment":

            assessments[0][
                "eligible_for_established_fact"
            ] = not assessments[0][
                "eligible_for_established_fact"
            ]

        elif scenario == "duplicated_assessment":

            assessments.append(
                deepcopy(assessments[0])
            )

        elif scenario == "reversed_assessments":

            assessments.reverse()

        return result

    def forbidden_report(*args, **kwargs):

        report_calls.append(True)

        raise AssertionError(
            "Report reached after assessment integrity failure."
        )

    monkeypatch.setattr(
        orchestration,
        "analyze_case_v1",
        defective_engine,
    )

    monkeypatch.setattr(
        orchestration,
        "generate_legal_deliverables_s7",
        forbidden_report,
    )

    monkeypatch.setattr(
        orchestration,
        "generate_legal_report_s8",
        forbidden_report,
    )

    orchestrator = make_orchestrator(
        manifest,
        reviews,
        response,
    )

    with pytest.raises(
        ValueError,
        match="E2E documentary assessments differ from preflight",
    ):

        execute(orchestrator, inputs, mode)

    assert report_calls == []


@pytest.mark.parametrize(
    "mode",
    ["prepared", "live"],
)
def test_preflight_metadata_minimization(
    live_inputs, mode
):
    """Expose counts and safety flags, not internal fingerprints."""

    inputs, manifest, reviews, response = live_inputs

    orchestrator = make_orchestrator(
        manifest,
        reviews,
        response,
    )

    result = execute(
        orchestrator,
        inputs,
        mode,
    )

    context = result["business_preflight_context"]

    assert set(context) == {
        "preflight_version",
        "preflight_validated",
        "ds3_document_count",
        "ds5_exchange_count",
        "documentary_fact_count",
        "confirmed_fact_count",
        "unconfirmed_fact_count",
        "official_authenticity_confirmed",
        "lawyer_validated",
        "legal_conclusion",
    }

    assert context["preflight_validated"] is True
    assert context["documentary_fact_count"] == 4
    assert context["confirmed_fact_count"] == 1
    assert context["unconfirmed_fact_count"] == 3

    assert context["official_authenticity_confirmed"] is False
    assert context["lawyer_validated"] is False
    assert context["legal_conclusion"] is None
