"""Permanent qualification of mandatory E2E salary business assessments."""

from copy import deepcopy

import pytest

import src.track_a_legal.v1_e2e_orchestrator as orchestration

from src.track_a_legal.tests.test_v1_e2e_salary_correlation_integration import (
    linked_e2e_inputs,
    live_inputs,
    retrieval_inputs,
    e2e_inputs,
    mixed_inputs,
    multi_reviewed_inputs,
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
    make_pipeline,
    execute,
)

from src.track_a_legal.v1_e2e_salary_business_validation import (
    assess_salary_business_consistency,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)

from src.track_a_legal.v1_e2e_salary_correlation import (
    validate_salary_correlation,
)


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_business_assessment_execution_order(
    linked_e2e_inputs, monkeypatch, mode
):
    """Require business assessment before retrieval and legal analysis."""

    inputs, coverage, reviews, response, decision = (
        linked_e2e_inputs
    )

    calls = []

    components = {
        "validate_e2e_preflight": "preflight",
        "assess_salary_business_consistency": "business",
        "analyze_case_v1": "analysis",
        "generate_legal_deliverables_s7": "s7",
        "generate_legal_report_s8": "s8",
    }

    def observe(original, label):

        def wrapped(*args, **kwargs):

            calls.append(label)

            return original(*args, **kwargs)

        return wrapped

    for name, label in components.items():

        monkeypatch.setattr(
            orchestration,
            name,
            observe(
                getattr(orchestration, name),
                label,
            ),
        )

    pipeline = make_pipeline(
        coverage,
        reviews,
        response,
        decision,
        calls,
    )

    result = execute(pipeline, inputs, mode)

    expected = [
        "manifest",
        "preflight",
        "correlation",
        "business",
    ]

    if mode == "live":
        expected.append("authorization")
        expected.append("ds2")

    expected.extend(["analysis", "s7", "s8"])

    assert calls == expected

    context = result["salary_business_context"]

    assert context["business_assessment_performed"] is True

    assert context["salary_exchange_count"] == 9

    assert context["temporal_status_counts"] == {
        "within_all_document_periods": 1,
        "outside_at_least_one_document_period": 0,
        "not_verifiable": 0,
        "not_applicable": 8,
    }


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize(
    "scenario",
    [
        "assessment_failed",
        "correlation_not_validated",
        "foreign_case",
        "foreign_request",
        "incorrect_count",
        "missing_assessment",
        "duplicate_assessment",
        "unknown_salary_id",
        "modified_subject",
        "modified_association_mode",
        "missing_document",
        "unknown_document",
        "invalid_temporal_status",
        "invalid_temporal_mode",
        "employee_verified",
        "professional_verified",
        "legal_applicability_verified",
        "automatic_amount_comparison",
        "automatic_salary_debt",
        "automatic_legal_conclusion",
        "root_authenticated_association",
        "root_temporal_verification",
        "root_lawyer_validation",
        "root_salary_debt",
        "root_legal_conclusion",
    ],
)
def test_invalid_business_assessment_blocks_execution(
    linked_e2e_inputs, monkeypatch, mode, scenario
):
    """Reject defective business assessments before DS2 and DS4."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    calls = []

    original = orchestration.assess_salary_business_consistency

    def defective_assessment(*args, **kwargs):

        calls.append("business")

        result = original(*args, **kwargs)

        assessments = result["assessments"]

        linked = next(
            item
            for item in assessments
            if item["association_mode"] == "document_linked"
        )

        if scenario == "assessment_failed":
            result["business_assessment_performed"] = False

        elif scenario == "correlation_not_validated":
            result["structural_correlation_validated"] = False

        elif scenario == "foreign_case":
            result["case_id"] = "OTHER"

        elif scenario == "foreign_request":
            result["request_id"] = "OTHER"

        elif scenario == "incorrect_count":
            result["salary_exchange_count"] = 999

        elif scenario == "missing_assessment":
            assessments.pop()

        elif scenario == "duplicate_assessment":
            assessments.append(deepcopy(assessments[0]))

        elif scenario == "unknown_salary_id":
            linked["ds5_request_id"] = "UNKNOWN"

        elif scenario == "modified_subject":
            linked["subject_id"] = "OTHER"

        elif scenario == "modified_association_mode":
            linked["association_mode"] = "independent_simulation"

        elif scenario == "missing_document":
            linked["document_period_assessments"] = []

        elif scenario == "unknown_document":
            linked["document_period_assessments"][0][
                "document_id"
            ] = "UNKNOWN"

        elif scenario == "invalid_temporal_status":
            linked["temporal_status"] = "AUTOMATICALLY_VERIFIED"

        elif scenario == "invalid_temporal_mode":
            linked["temporal_status"] = "not_applicable"

        elif scenario == "employee_verified":
            linked["employee_role_verified"] = True

        elif scenario == "professional_verified":
            linked["professional_consistency_verified"] = True

        elif scenario == "legal_applicability_verified":
            linked["legal_applicability_verified"] = True

        elif scenario == "automatic_amount_comparison":
            linked["salary_amount_comparison_performed"] = True

        elif scenario == "automatic_salary_debt":
            linked["salary_debt"] = "100.000"

        elif scenario == "automatic_legal_conclusion":
            linked["legal_conclusion"] = "INVALID"

        elif scenario == "root_authenticated_association":
            result["association_authenticated"] = True

        elif scenario == "root_temporal_verification":
            result["temporal_business_consistency_verified"] = True

        elif scenario == "root_lawyer_validation":
            result["lawyer_validated"] = True

        elif scenario == "root_salary_debt":
            result["salary_debt"] = "100.000"

        elif scenario == "root_legal_conclusion":
            result["legal_conclusion"] = "INVALID"

        return result

    monkeypatch.setattr(
        orchestration,
        "assess_salary_business_consistency",
        defective_assessment,
    )

    def forbidden_component(*args, **kwargs):

        calls.append("forbidden_component")

        raise AssertionError(
            "Execution reached after invalid business assessment."
        )

    for component in (
        "analyze_case_v1",
        "generate_legal_deliverables_s7",
        "generate_legal_report_s8",
    ):

        monkeypatch.setattr(
            orchestration,
            component,
            forbidden_component,
        )

    pipeline = make_pipeline(
        coverage,
        reviews,
        response,
        decision,
        calls,
    )

    with pytest.raises(ValueError):

        execute(pipeline, inputs, mode)

    assert calls == [
        "manifest",
        "correlation",
        "business",
    ]


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize(
    "prefix,expected_status",
    [
        (
            "demo-rapport-01",
            "within_all_document_periods",
        ),
        (
            "demo-rapport-02",
            "outside_at_least_one_document_period",
        ),
        (
            "demo-rapport-07",
            "not_verifiable",
        ),
    ],
)
def test_real_temporal_statuses_preserved(
    linked_e2e_inputs, mode, prefix, expected_status
):
    """Preserve actual temporal observations from reference exchanges."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    manifest = decision["correlation_manifest"]

    document = inputs["ds3_documents"][0]

    # Authorize one selected exchange using a fixed test reference.
    for association in manifest["associations"]:

        linked = association["ds5_request_id"].startswith(
            prefix
        )

        association["association_mode"] = (
            "document_linked"
            if linked
            else "independent_simulation"
        )

        association["subject_id"] = (
            document["subject_id"] if linked else None
        )

        association["document_ids"] = (
            [document["response"]["document_id"]]
            if linked
            else []
        )

    reference = validate_salary_correlation(
        request=inputs["request"],
        ds3_documents=inputs["ds3_documents"],
        ds5_exchanges=inputs["ds5_exchanges"],
        correlation_manifest=manifest,
    )

    decision["expected_correlation_sha256"] = (
        canonical_fingerprint(reference)
    )

    pipeline = make_pipeline(
        coverage,
        reviews,
        response,
        decision,
        [],
    )

    result = execute(pipeline, inputs, mode)

    context = result["salary_business_context"]

    counts = context["temporal_status_counts"]

    assert counts[expected_status] == 1

    assert counts["not_applicable"] == 8

    assert sum(counts.values()) == 9

    assert context[
        "temporal_business_consistency_verified"
    ] is False

    assert context["legal_conclusion"] is None

    assert context["salary_debt"] is None


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_business_metadata_minimization(
    linked_e2e_inputs, mode
):
    """Export aggregate metadata without private professional details."""

    inputs, coverage, reviews, response, decision = (
        linked_e2e_inputs
    )

    result = execute(
        make_pipeline(
            coverage,
            reviews,
            response,
            decision,
            [],
        ),
        inputs,
        mode,
    )

    context = result["salary_business_context"]

    assert set(context) == {
        "assessment_version",
        "business_assessment_performed",
        "salary_exchange_count",
        "temporal_status_counts",
        "association_authenticated",
        "employee_role_verified",
        "professional_consistency_verified",
        "temporal_business_consistency_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
        "salary_debt",
        "legal_conclusion",
    }

    for field in (
        "association_authenticated",
        "employee_role_verified",
        "professional_consistency_verified",
        "temporal_business_consistency_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
    ):

        assert context[field] is False

    assert context["salary_debt"] is None

    assert context["legal_conclusion"] is None


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_empty_salary_business_context(
    linked_e2e_inputs, mode
):
    """Support explicit absence of salary assessments."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    inputs["ds5_exchanges"] = []

    coverage["manifest"]["expected_ds5_request_ids"] = []

    result = execute(
        make_pipeline(
            coverage,
            reviews,
            response,
            decision,
            [],
            provider_enabled=False,
        ),
        inputs,
        mode,
    )

    context = result["salary_business_context"]

    assert context["business_assessment_performed"] is True

    assert context["salary_exchange_count"] == 0

    assert sum(
        context["temporal_status_counts"].values()
    ) == 0


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_business_assessment_failure_blocks_execution(
    linked_e2e_inputs, monkeypatch, mode
):
    """Do not continue after a business assessment exception."""

    inputs, coverage, reviews, response, decision = (
        linked_e2e_inputs
    )

    calls = []

    def failing_assessment(*args, **kwargs):

        calls.append("business")

        raise ValueError(
            "Business assessment unavailable."
        )

    def forbidden_analysis(*args, **kwargs):

        calls.append("analysis")

        raise AssertionError("Unexpected analysis.")

    monkeypatch.setattr(
        orchestration,
        "assess_salary_business_consistency",
        failing_assessment,
    )

    monkeypatch.setattr(
        orchestration,
        "analyze_case_v1",
        forbidden_analysis,
    )

    with pytest.raises(
        ValueError,
        match="Business assessment unavailable",
    ):

        execute(
            make_pipeline(
                coverage,
                reviews,
                response,
                decision,
                calls,
            ),
            inputs,
            mode,
        )

    assert calls == [
        "manifest",
        "correlation",
        "business",
    ]
