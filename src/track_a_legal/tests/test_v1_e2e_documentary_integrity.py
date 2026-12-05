"""Permanent qualification of prevalidated documentary integrity."""

from copy import deepcopy

import pytest

import src.track_a_legal.v1_e2e_orchestrator as orchestration

import src.track_a_legal.v1_ds3_mixed_document_projection as projection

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
def test_reports_match_prevalidated_projection(
    linked_e2e_inputs, mode
):
    """Bind both final reports to the initial documentary projection."""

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

        context = result[report_name][
            "ds3_document_context"
        ]

        assert canonical_fingerprint(context) == (
            preflight["documentary_projection_sha256"]
        )

        assert context["document_count"] == 2

        assert context["confirmed_fact_count"] == 1


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize("stage", ["s7", "s8"])
@pytest.mark.parametrize(
    "scenario",
    [
        "modified_fact_id",
        "modified_subject_id",
        "modified_currency",
        "modified_citation",
        "modified_confirmation",
        "modified_assessment",
        "modified_document_status",
        "unexpected_private_field",
    ],
)
def test_modified_report_projection_rejected(
    linked_e2e_inputs,
    monkeypatch,
    mode,
    stage,
    scenario,
):
    """Reject altered projections even when coverage remains unchanged."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    component_name = (
        "generate_legal_deliverables_s7"
        if stage == "s7"
        else "generate_legal_report_s8"
    )

    original = getattr(
        orchestration,
        component_name,
    )

    calls = []

    def modified_report(*args, **kwargs):

        calls.append(stage)

        result = original(*args, **kwargs)

        context = result["ds3_document_context"]

        document = context["documents"][0]

        fact = document["documentary_facts"][0]

        if scenario == "modified_fact_id":

            fact["fact_id"] += "-MODIFIED"

        elif scenario == "modified_subject_id":

            fact["subject_id"] = "OTHER-SUBJECT"

        elif scenario == "modified_currency":

            fact["currency"] = "EUR"

        elif scenario == "modified_citation":

            fact["citations"]["monetary_source"][
                "citation_id"
            ] = "MODIFIED-CITATION"

        elif scenario == "modified_confirmation":

            fact["confirmation_verified"] = (
                not fact["confirmation_verified"]
            )

        elif scenario == "modified_assessment":

            fact["assessment"][
                "eligible_for_established_fact"
            ] = not fact["assessment"][
                "eligible_for_established_fact"
            ]

        elif scenario == "modified_document_status":

            document["assessment_status"] = "MODIFIED"

        elif scenario == "unexpected_private_field":

            fact["private_test_field"] = "SYNTHETIC"

        return result

    monkeypatch.setattr(
        orchestration,
        component_name,
        modified_report,
    )

    # S8 must never be invoked after an invalid S7 projection.
    if stage == "s7":

        def forbidden_s8(*args, **kwargs):

            calls.append("forbidden_s8")

            raise AssertionError(
                "S8 reached after invalid S7 projection."
            )

        monkeypatch.setattr(
            orchestration,
            "generate_legal_report_s8",
            forbidden_s8,
        )

    pipeline = make_pipeline(
        coverage,
        reviews,
        response,
        decision,
        [],
    )

    with pytest.raises(
        ValueError,
        match="Prevalidated documentary projection integrity mismatch",
    ):

        execute(pipeline, inputs, mode)

    assert calls == [stage]


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize("reconstruction", [1, 2])
def test_full_context_mutation_rejected(
    linked_e2e_inputs,
    monkeypatch,
    mode,
    reconstruction,
):
    """Detect changes hidden outside the minimized public projection."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    original = projection.build_ds3_mixed_document_context

    calls = []

    def modified_context(*args, **kwargs):

        context = original(*args, **kwargs)

        calls.append("reconstruction")

        if len(calls) == reconstruction:

            # Add an internal marker that the projection allowlist
            # would normally omit.
            context["internal_test_marker"] = "MODIFIED"

        return context

    monkeypatch.setattr(
        projection,
        "build_ds3_mixed_document_context",
        modified_context,
    )

    pipeline = make_pipeline(
        coverage,
        reviews,
        response,
        decision,
        [],
    )

    with pytest.raises(
        ValueError,
        match="Prevalidated documentary context integrity mismatch",
    ):

        execute(pipeline, inputs, mode)

    assert len(calls) == reconstruction


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize(
    "field",
    [
        "documentary_context_sha256",
        "documentary_projection_sha256",
    ],
)
def test_modified_preflight_reference_rejected(
    linked_e2e_inputs,
    monkeypatch,
    mode,
    field,
):
    """Reject incorrect preflight references before returning reports."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    original = orchestration.validate_e2e_preflight

    def modified_preflight(*args, **kwargs):

        result = original(*args, **kwargs)

        digest = result[field]

        result[field] = (
            ("0" if digest[0] != "0" else "1")
            + digest[1:]
        )

        return result

    monkeypatch.setattr(
        orchestration,
        "validate_e2e_preflight",
        modified_preflight,
    )

    pipeline = make_pipeline(
        coverage,
        reviews,
        response,
        decision,
        [],
    )

    with pytest.raises(
        ValueError,
        match="Prevalidated documentary .* integrity mismatch",
    ):

        execute(pipeline, inputs, mode)


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_identical_forged_projections_rejected(
    linked_e2e_inputs,
    monkeypatch,
    mode,
):
    """Equality between two forged reports is not sufficient."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    original = projection._project_validated_context

    calls = []

    def forged_projection(context):

        result = original(context)

        calls.append("projection")

        # Both report reconstructions would receive the same
        # falsified public value.
        result["documents"][0]["documentary_facts"][0][
            "currency"
        ] = "EUR"

        return result

    monkeypatch.setattr(
        projection,
        "_project_validated_context",
        forged_projection,
    )

    pipeline = make_pipeline(
        coverage,
        reviews,
        response,
        decision,
        [],
    )

    with pytest.raises(
        ValueError,
        match="Prevalidated documentary projection integrity mismatch",
    ):

        execute(pipeline, inputs, mode)

    assert calls == ["projection"]


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_documentary_integrity_metadata_privacy(
    linked_e2e_inputs, mode
):
    """Do not expose private documentary fingerprints in reports."""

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

    forbidden_fields = {
        "documentary_context_sha256",
        "documentary_projection_sha256",
        "expected_context_sha256",
        "expected_ds3_context_sha256",
    }

    def inspect(value):

        if isinstance(value, dict):

            assert not forbidden_fields.intersection(value)

            for child in value.values():

                inspect(child)

        elif isinstance(value, list):

            for child in value:

                inspect(child)

    inspect(result)


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_documentary_integrity_source_isolation(
    linked_e2e_inputs, mode
):
    """Preserve the original documentary and authorization sources."""

    inputs, coverage, reviews, response, decision = (
        linked_e2e_inputs
    )

    snapshot = deepcopy(inputs)

    reference = deepcopy(
        coverage.ds2_authorization_decision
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

    result["deliverable_s7"][
        "ds3_document_context"
    ]["documents"].clear()

    assert len(
        result["report_s8"][
            "ds3_document_context"
        ]["documents"]
    ) == 2

    assert inputs == snapshot

    assert coverage.ds2_authorization_decision == reference
