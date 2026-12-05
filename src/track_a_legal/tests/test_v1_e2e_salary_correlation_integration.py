"""Permanent qualification of mandatory trusted salary correlation."""

from copy import deepcopy

import pytest

import src.track_a_legal.v1_e2e_orchestrator as orchestration

from src.track_a_legal.v1_e2e_orchestrator import (
    StrictDS4E2EOrchestrator,
)

from src.track_a_legal.tests.test_v1_e2e_live_pipeline import (
    live_inputs,
    retrieval_inputs,
    e2e_inputs,
    mixed_inputs,
    multi_reviewed_inputs,
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
    make_reference_backend,
)

from src.track_a_legal.v1_e2e_salary_correlation import (
    validate_salary_correlation,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


@pytest.fixture
def linked_e2e_inputs(live_inputs):
    """Prepare an explicit independently stored documentary association."""

    inputs, coverage, reviews, response = deepcopy(live_inputs)

    decision = deepcopy(coverage.correlation_decision)

    document = inputs["ds3_documents"][0]

    association = decision["correlation_manifest"][
        "associations"
    ][0]

    association["association_mode"] = "document_linked"

    association["subject_id"] = document["subject_id"]

    association["document_ids"] = [
        document["response"]["document_id"]
    ]

    # Build the fixed reference before negative-test mutations.
    correlation = validate_salary_correlation(
        request=inputs["request"],
        ds3_documents=inputs["ds3_documents"],
        ds5_exchanges=inputs["ds5_exchanges"],
        correlation_manifest=decision[
            "correlation_manifest"
        ],
    )

    decision["expected_correlation_sha256"] = (
        canonical_fingerprint(correlation)
    )

    return inputs, coverage, reviews, response, decision



from src.track_a_legal.tests.test_v1_e2e_live_pipeline import (
    make_ds2_authorization_provider,
)


def make_pipeline(
    coverage,
    reviews,
    response,
    decision,
    calls,
    *,
    provider_enabled=True,
):
    """Configure independently stored test-only providers."""

    coverage = deepcopy(coverage)
    decision = deepcopy(decision)

    def manifest_provider(**scope):

        calls.append("manifest")

        return deepcopy(coverage)

    def correlation_provider(**scope):

        calls.append("correlation")

        assert scope == {
            "case_id": coverage["case_id"],
            "request_id": coverage["request_id"],
        }

        return deepcopy(decision)

    def retrieval_provider(request, *, live):

        assert live is True

        calls.append("ds2")

        return deepcopy(response)

    return StrictDS4E2EOrchestrator(
        ds2_authorization_provider=make_ds2_authorization_provider(coverage, calls),
        manifest_provider=manifest_provider,
        review_verifier=make_reference_backend(reviews),
        correlation_provider=(
            correlation_provider
            if provider_enabled
            else None
        ),
        retrieval_provider=retrieval_provider,
    )


def execute(orchestrator, inputs, mode):
    """Execute either supported orchestration path."""

    arguments = deepcopy(inputs)

    if mode == "prepared":

        arguments.pop("ds2_request")

        return orchestrator.run(**arguments)

    return orchestrator.run_live(**arguments)


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_document_linked_pipeline(
    linked_e2e_inputs, mode
):
    """Execute the complete pipeline with an explicit association."""

    inputs, coverage, reviews, response, decision = (
        linked_e2e_inputs
    )

    snapshot = deepcopy(linked_e2e_inputs)

    calls = []

    pipeline = make_pipeline(
        coverage,
        reviews,
        response,
        decision,
        calls,
    )

    result = execute(pipeline, inputs, mode)

    expected = ["manifest", "correlation"]

    if mode == "live":
        expected.append("authorization")
        expected.append("ds2")

    assert calls == expected

    context = result["salary_correlation_context"]

    assert context["correlation_status"] == "reference_matched"

    assert context["backend_trust_checks_passed"] is True

    assert context["independent_reference_matched"] is True

    assert context["salary_exchange_count"] == 9

    assert context["document_linked_count"] == 1

    assert context["independent_simulation_count"] == 8

    assert len(result["deliverable_s7"]["sections"]) == 5
    assert len(result["report_s8"]["sections"]) == 10

    assert linked_e2e_inputs == snapshot


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize(
    "scenario",
    [
        "missing_provider",
        "unauthenticated_actor",
        "unauthorized_actor",
        "stale_associations",
        "foreign_case",
        "foreign_request",
        "wrong_digest",
        "association_downgrade",
        "association_upgrade",
        "modified_salary_request",
        "modified_salary_response",
    ],
)
def test_invalid_correlation_blocks_execution(
    linked_e2e_inputs, monkeypatch, mode, scenario
):
    """Block legal retrieval and analysis after correlation failure."""

    inputs, coverage, reviews, response, decision = deepcopy(
        linked_e2e_inputs
    )

    associations = decision["correlation_manifest"][
        "associations"
    ]

    linked = next(
        item for item in associations
        if item["association_mode"] == "document_linked"
    )

    simulation = next(
        item for item in associations
        if item["association_mode"] == "independent_simulation"
    )

    if scenario == "unauthenticated_actor":

        decision["actor_authenticated"] = False

    elif scenario == "unauthorized_actor":

        decision["actor_authorized"] = False

    elif scenario == "stale_associations":

        decision["associations_current"] = False

    elif scenario == "foreign_case":

        decision["case_id"] = "OTHER"

    elif scenario == "foreign_request":

        decision["request_id"] = "OTHER"

    elif scenario == "wrong_digest":

        digest = decision["expected_correlation_sha256"]

        decision["expected_correlation_sha256"] = (
            ("0" if digest[0] != "0" else "1") + digest[1:]
        )

    elif scenario == "association_downgrade":

        linked["association_mode"] = "independent_simulation"
        linked["subject_id"] = None
        linked["document_ids"] = []

    elif scenario == "association_upgrade":

        simulation["association_mode"] = "document_linked"
        simulation["subject_id"] = linked["subject_id"]
        simulation["document_ids"] = deepcopy(
            linked["document_ids"]
        )

    elif scenario == "modified_salary_request":

        request = inputs["ds5_exchanges"][0]["request"]

        request["lang"] = (
            "ar" if request["lang"] == "fr" else "fr"
        )

    elif scenario == "modified_salary_response":

        inputs["ds5_exchanges"][0]["response"][
            "computed_by"
        ] += ".modified"

    calls = []

    def forbidden_component(*args, **kwargs):

        calls.append("forbidden_component")

        raise AssertionError(
            "Execution reached after invalid correlation."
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
        provider_enabled=(scenario != "missing_provider"),
    )

    with pytest.raises(ValueError):

        execute(pipeline, inputs, mode)

    expected = ["manifest"]

    if scenario != "missing_provider":
        expected.append("correlation")

    assert calls == expected


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_empty_salary_collection(
    linked_e2e_inputs, mode
):
    """Require no correlation provider for explicit empty collections."""

    inputs, coverage, reviews, response, decision = deepcopy(
        linked_e2e_inputs
    )

    inputs["ds5_exchanges"] = []

    coverage["manifest"]["expected_ds5_request_ids"] = []

    calls = []

    pipeline = make_pipeline(
        coverage,
        reviews,
        response,
        decision,
        calls,
        provider_enabled=False,
    )

    result = execute(pipeline, inputs, mode)

    expected = ["manifest"]

    if mode == "live":
        expected.append("authorization")
        expected.append("ds2")

    assert calls == expected

    context = result["salary_correlation_context"]

    assert context["correlation_status"] == "not_provided"

    assert context["salary_exchange_count"] == 0
    assert context["document_linked_count"] == 0

    assert context["independent_simulation_count"] == 0

    assert context["backend_trust_checks_passed"] is False

    assert context["independent_reference_matched"] is False


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_correlation_metadata_minimization(
    linked_e2e_inputs, mode
):
    """Prevent internal reference disclosure in public metadata."""

    inputs, coverage, reviews, response, decision = (
        linked_e2e_inputs
    )

    pipeline = make_pipeline(
        coverage,
        reviews,
        response,
        decision,
        [],
    )

    result = execute(pipeline, inputs, mode)

    context = result["salary_correlation_context"]

    assert set(context) == {
        "resolution_version",
        "correlation_status",
        "backend_trust_checks_passed",
        "independent_reference_matched",
        "salary_exchange_count",
        "document_linked_count",
        "independent_simulation_count",
        "association_authenticated",
        "temporal_business_consistency_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
        "salary_debt",
        "legal_conclusion",
    }

    for field in (
        "association_authenticated",
        "temporal_business_consistency_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
    ):

        assert context[field] is False

    assert context["salary_debt"] is None
    assert context["legal_conclusion"] is None


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_backend_failure_blocks_execution(
    linked_e2e_inputs, monkeypatch, mode
):
    """Fail closed when the correlation backend is unavailable."""

    inputs, coverage, reviews, response, _ = (
        linked_e2e_inputs
    )

    calls = []

    def manifest_provider(**scope):

        calls.append("manifest")

        return deepcopy(coverage)

    def failing_provider(**scope):

        calls.append("correlation")

        raise RuntimeError("Backend unavailable.")

    def forbidden_component(*args, **kwargs):

        calls.append("forbidden_component")

        raise AssertionError("Unexpected execution.")

    monkeypatch.setattr(
        orchestration,
        "analyze_case_v1",
        forbidden_component,
    )

    pipeline = StrictDS4E2EOrchestrator(
        manifest_provider=manifest_provider,
        review_verifier=make_reference_backend(reviews),
        correlation_provider=failing_provider,
        retrieval_provider=forbidden_component,
    )

    with pytest.raises(
        ValueError,
        match="Trusted salary correlation retrieval failed",
    ):

        execute(pipeline, inputs, mode)

    assert calls == ["manifest", "correlation"]


@pytest.mark.parametrize(
    "provider",
    [True, "invalid", 123],
)
def test_invalid_provider_configuration(
    linked_e2e_inputs, provider
):
    """Reject invalid application configuration."""

    _, coverage, reviews, _, _ = linked_e2e_inputs

    with pytest.raises(
        ValueError,
        match="Invalid salary correlation provider configuration",
    ):

        StrictDS4E2EOrchestrator(
            manifest_provider=lambda **scope: deepcopy(coverage),
            review_verifier=make_reference_backend(reviews),
            correlation_provider=provider,
        )
