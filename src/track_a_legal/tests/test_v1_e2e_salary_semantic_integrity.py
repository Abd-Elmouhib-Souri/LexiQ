"""Permanent qualification of salary business semantic integrity."""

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

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize(
    "scenario",
    [
        "modified_calculation_date",
        "modified_calculation_date_status",
        "modified_period_start",
        "modified_period_end",
        "modified_document_temporal_status",
        "modified_aggregate_temporal_status",
        "modified_document_reason",
        "modified_declared_party_role",
        "modified_response_status",
        "modified_professional_sector",
        "modified_professional_category",
        "modified_professional_origin",
        "modified_professional_availability",
        "false_professional_verification",
        "missing_professional_field",
        "unexpected_professional_field",
        "modified_assessment_version",
        "reordered_assessments",
        "unexpected_assessment_metadata",
        "unexpected_root_metadata",
    ],
)
def test_semantic_falsification_rejected(
    linked_e2e_inputs,
    monkeypatch,
    mode,
    scenario,
):
    """Reject semantically altered but structurally plausible results."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    snapshot = deepcopy(inputs)

    original = orchestration.assess_salary_business_consistency

    calls = []

    def falsified_assessment(*args, **kwargs):

        calls.append("business")

        result = original(*args, **kwargs)

        initial_digest = canonical_fingerprint(result)

        linked = next(
            item
            for item in result["assessments"]
            if item["association_mode"] == "document_linked"
        )

        document = linked["document_period_assessments"][0]

        fields = linked["professional_fields"]

        # Preserve identifiers, coverage and association structure.
        if scenario == "modified_calculation_date":

            linked["calculation_date"] = "2026-04-01"

        elif scenario == "modified_calculation_date_status":

            linked["calculation_date_status"] = "missing"

        elif scenario == "modified_period_start":

            document["period_start"] = "2026-02-01"

        elif scenario == "modified_period_end":

            document["period_end"] = "2026-04-30"

        elif scenario == "modified_document_temporal_status":

            document["temporal_status"] = (
                "outside_document_period"
            )

        elif scenario == "modified_aggregate_temporal_status":

            linked["temporal_status"] = (
                "outside_at_least_one_document_period"
            )

        elif scenario == "modified_document_reason":

            document["reason"] = (
                "DOCUMENT_PERIOD_UNAVAILABLE"
            )

        elif scenario == "modified_declared_party_role":

            linked["declared_party_role"] = (
                "SYNTHETIC_MODIFIED_ROLE"
            )

        elif scenario == "modified_response_status":

            linked["ds5_response_status"] = (
                "refus"
                if linked["ds5_response_status"] != "refus"
                else "ok"
            )

        elif scenario == "modified_professional_sector":

            fields["secteur"]["value"] = (
                "SYNTHETIC_MODIFIED_SECTOR"
            )

        elif scenario == "modified_professional_category":

            fields["categorie"]["value"] = (
                "SYNTHETIC_MODIFIED_CATEGORY"
            )

        elif scenario == "modified_professional_origin":

            fields["categorie"]["declared_origin"] = (
                "SYNTHETIC_MODIFIED_ORIGIN"
            )

        elif scenario == "modified_professional_availability":

            current = fields["categorie"]["availability"]

            fields["categorie"]["availability"] = (
                "missing"
                if current == "declared"
                else "declared"
            )

        elif scenario == "false_professional_verification":

            fields["categorie"]["independently_verified"] = True

        elif scenario == "missing_professional_field":

            fields.pop("categorie")

        elif scenario == "unexpected_professional_field":

            fields["synthetic_field"] = {
                "value": "SYNTHETIC",
                "declared_origin": None,
                "availability": "declared",
                "independently_verified": False,
            }

        elif scenario == "modified_assessment_version":

            result["assessment_version"] = (
                "ds4_salary_business_assessment.modified"
            )

        elif scenario == "reordered_assessments":

            result["assessments"].reverse()

        elif scenario == "unexpected_assessment_metadata":

            linked["synthetic_test_metadata"] = True

        elif scenario == "unexpected_root_metadata":

            result["synthetic_test_metadata"] = True

        # Ensure that every scenario performs a real mutation.
        assert canonical_fingerprint(result) != initial_digest

        return result

    monkeypatch.setattr(
        orchestration,
        "assess_salary_business_consistency",
        falsified_assessment,
    )

    def forbidden_component(*args, **kwargs):

        calls.append("forbidden_component")

        raise AssertionError(
            "Execution reached after semantic corruption."
        )

    # Reject corruption before authorization, retrieval or analysis.
    for component in (
        "authorize_ds2_retrieval",
        "prepare_e2e_ds2_sources",
        "analyze_case_v1",
        "generate_legal_deliverables_s7",
        "generate_legal_report_s8",
    ):

        monkeypatch.setattr(
            orchestration,
            component,
            forbidden_component,
        )

    with pytest.raises(
        ValueError,
        match="Salary business semantic integrity mismatch",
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

    assert inputs == snapshot


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_semantic_reference_is_deterministic(
    linked_e2e_inputs,
    monkeypatch,
    mode,
):
    """Require the primary assessment and reference to agree exactly."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    primary = orchestration.assess_salary_business_consistency

    reference = orchestration._reconstruct_salary_business_reference

    captured = {}

    def capture_primary(*args, **kwargs):

        result = primary(*args, **kwargs)

        captured["primary"] = canonical_fingerprint(result)

        return result

    def capture_reference(*args, **kwargs):

        result = reference(*args, **kwargs)

        captured["reference"] = canonical_fingerprint(result)

        return result

    monkeypatch.setattr(
        orchestration,
        "assess_salary_business_consistency",
        capture_primary,
    )

    monkeypatch.setattr(
        orchestration,
        "_reconstruct_salary_business_reference",
        capture_reference,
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

    assert set(captured) == {"primary", "reference"}

    assert captured["primary"] == captured["reference"]

    context = result["salary_business_context"]

    assert context["salary_exchange_count"] == 9

    assert sum(context["temporal_status_counts"].values()) == 9

    assert context["legal_conclusion"] is None

    assert context["salary_debt"] is None


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_semantic_reference_failure_blocks_execution(
    linked_e2e_inputs,
    monkeypatch,
    mode,
):
    """Fail closed when reference reconstruction is unavailable."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    calls = []

    def failing_reference(*args, **kwargs):

        calls.append("reference")

        raise ValueError(
            "Synthetic semantic reference failure."
        )

    monkeypatch.setattr(
        orchestration,
        "_reconstruct_salary_business_reference",
        failing_reference,
    )

    def forbidden_component(*args, **kwargs):

        calls.append("forbidden_component")

        raise AssertionError("Unexpected execution.")

    for component in (
        "authorize_ds2_retrieval",
        "prepare_e2e_ds2_sources",
        "analyze_case_v1",
        "generate_legal_deliverables_s7",
        "generate_legal_report_s8",
    ):

        monkeypatch.setattr(
            orchestration,
            component,
            forbidden_component,
        )

    with pytest.raises(
        ValueError,
        match="Synthetic semantic reference failure",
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
        "reference",
    ]


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_empty_semantic_reference(
    linked_e2e_inputs,
    mode,
):
    """Preserve integrity when no salary exchanges are supplied."""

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

    assert context["salary_exchange_count"] == 0

    assert sum(context["temporal_status_counts"].values()) == 0

    assert context["legal_conclusion"] is None

    assert context["salary_debt"] is None
