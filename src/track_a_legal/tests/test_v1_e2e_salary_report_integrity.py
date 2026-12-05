"""Permanent qualification of prevalidated salary report integrity."""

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

from src.track_a_legal.v1_e2e_preflight import (
    validate_e2e_preflight,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)

from src.track_a_legal.tests.test_v1_e2e_live_pipeline import (
    make_reference_backend,
)


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_reports_match_prevalidated_salary_context(
    linked_e2e_inputs, mode
):
    """Require both salary reports to match the initial reference."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    preflight = validate_e2e_preflight(
        request=inputs["request"],
        ds3_documents=inputs["ds3_documents"],
        ds5_exchanges=inputs["ds5_exchanges"],
        review_verifier=make_reference_backend(reviews),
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

    for report_name in (
        "deliverable_s7",
        "report_s8",
    ):

        context = result[report_name]["ds5_salary_context"]

        assert canonical_fingerprint(context) == (
            preflight["salary_context_sha256"]
        )

        assert len(context["salary_assessments"]) == 9

        assert context["salary_debt"] is None

        assert context["legal_conclusion"] is None


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize("stage", ["s7", "s8"])
@pytest.mark.parametrize(
    "scenario",
    [
        "modified_salary_amount",
        "modified_professional_category",
        "modified_calculation_date",
        "modified_original_request_id",
        "modified_original_response",
        "modified_assessment_status",
        "reordered_salary_assessments",
        "unexpected_assessment_field",
        "automatic_salary_debt",
        "automatic_legal_conclusion",
    ],
)
def test_modified_salary_report_rejected(
    linked_e2e_inputs,
    monkeypatch,
    mode,
    stage,
    scenario,
):
    """Reject altered salary contexts even with unchanged coverage."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    component = (
        "generate_legal_deliverables_s7"
        if stage == "s7"
        else "generate_legal_report_s8"
    )

    original = getattr(orchestration, component)

    calls = []

    def modified_report(*args, **kwargs):

        result = original(*args, **kwargs)

        calls.append(stage)

        context = result["ds5_salary_context"]

        assessments = context["salary_assessments"]

        assessment = assessments[0]

        request = assessment["original_request"]

        params = request["params"]

        if scenario == "modified_salary_amount":

            params["salaire_base_imprime"] = "9999.000"

        elif scenario == "modified_professional_category":

            params["categorie"] = "MODIFIED"

        elif scenario == "modified_calculation_date":

            params["date"] = "2025-01-01"

        elif scenario == "modified_original_request_id":

            request["request_id"] += "-MODIFIED"

        elif scenario == "modified_original_response":

            assessment["original_response"][
                "computed_by"
            ] += ".modified"

        elif scenario == "modified_assessment_status":

            context["assessment_status"] = "MODIFIED"

        elif scenario == "reordered_salary_assessments":

            assessments.reverse()

        elif scenario == "unexpected_assessment_field":

            assessment["unexpected_test_field"] = True

        elif scenario == "automatic_salary_debt":

            context["salary_debt"] = "100.000"

        elif scenario == "automatic_legal_conclusion":

            context["legal_conclusion"] = "INVALID"

        return result

    monkeypatch.setattr(
        orchestration,
        component,
        modified_report,
    )

    # Prevent S8 execution after an invalid S7 salary context.
    if stage == "s7":

        def forbidden_s8(*args, **kwargs):

            calls.append("forbidden_s8")

            raise AssertionError(
                "S8 reached after invalid salary context."
            )

        monkeypatch.setattr(
            orchestration,
            "generate_legal_report_s8",
            forbidden_s8,
        )

    with pytest.raises(
        ValueError,
        match=(
            "Prevalidated salary report context "
            "integrity mismatch: "
            + stage.upper()
        ),
    ):

        execute(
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

    assert calls == [stage]


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize("stage", ["s7", "s8"])
def test_missing_salary_context_rejected(
    linked_e2e_inputs,
    monkeypatch,
    mode,
    stage,
):
    """Reject reports that omit the mandatory salary context."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    component = (
        "generate_legal_deliverables_s7"
        if stage == "s7"
        else "generate_legal_report_s8"
    )

    original = getattr(orchestration, component)

    def incomplete_report(*args, **kwargs):

        result = original(*args, **kwargs)

        result.pop("ds5_salary_context")

        return result

    monkeypatch.setattr(
        orchestration,
        component,
        incomplete_report,
    )

    with pytest.raises(
        ValueError,
        match=(
            "Missing mandatory "
            + stage.upper()
            + " salary context"
        ),
    ):

        execute(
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


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_identical_salary_forgery_rejected(
    linked_e2e_inputs,
    monkeypatch,
    mode,
):
    """Reject identical forged contexts rather than trust equality."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    calls = []

    def forge(original, stage):

        def wrapped(*args, **kwargs):

            calls.append(stage)

            result = original(*args, **kwargs)

            result["ds5_salary_context"][
                "salary_assessments"
            ][0]["original_request"]["params"][
                "salaire_base_imprime"
            ] = "9999.000"

            return result

        return wrapped

    for name, stage in (
        ("generate_legal_deliverables_s7", "s7"),
        ("generate_legal_report_s8", "s8"),
    ):

        monkeypatch.setattr(
            orchestration,
            name,
            forge(getattr(orchestration, name), stage),
        )

    with pytest.raises(
        ValueError,
        match="Prevalidated salary report context integrity mismatch",
    ):

        execute(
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

    assert calls == ["s7"]


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_empty_salary_context_integrity(
    linked_e2e_inputs, mode
):
    """Preserve an explicitly empty prevalidated salary context."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    inputs["ds5_exchanges"] = []

    coverage["manifest"]["expected_ds5_request_ids"] = []

    preflight = validate_e2e_preflight(
        request=inputs["request"],
        ds3_documents=inputs["ds3_documents"],
        ds5_exchanges=[],
        review_verifier=make_reference_backend(reviews),
    )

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

    for report_name in (
        "deliverable_s7",
        "report_s8",
    ):

        context = result[report_name]["ds5_salary_context"]

        assert context["salary_assessments"] == []

        assert canonical_fingerprint(context) == (
            preflight["salary_context_sha256"]
        )


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_salary_integrity_metadata_privacy(
    linked_e2e_inputs, mode
):
    """Prevent disclosure of internal preflight fingerprints."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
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

    def inspect(value):

        if isinstance(value, dict):

            assert "salary_context_sha256" not in value

            for child in value.values():

                inspect(child)

        elif isinstance(value, list):

            for child in value:

                inspect(child)

    inspect(result)


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_salary_report_isolation(
    linked_e2e_inputs, mode
):
    """Prevent shared mutable salary contexts between reports."""

    inputs, coverage, reviews, response, decision = (
        linked_e2e_inputs
    )

    snapshot = deepcopy(inputs)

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

    result["deliverable_s7"]["ds5_salary_context"][
        "salary_assessments"
    ].clear()

    assert len(
        result["report_s8"]["ds5_salary_context"][
            "salary_assessments"
        ]
    ) == 9

    assert inputs == snapshot
