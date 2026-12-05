"""Permanent qualification of mandatory E2E DS2 authorization."""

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
    make_correlation_provider,
    make_ds2_authorization_provider,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


def make_pipeline(
    manifest,
    reviews,
    response,
    calls,
    *,
    authorization_enabled=True,
    failing_authorization=False,
):
    """Configure independently stored test-only dependencies."""

    manifest = deepcopy(manifest)

    authorization = deepcopy(
        manifest.ds2_authorization_decision
    )

    def manifest_provider(**scope):

        calls.append("manifest")

        return deepcopy(manifest)

    def authorization_provider(**scope):

        calls.append("authorization")

        if failing_authorization:

            raise RuntimeError(
                "Authorization backend unavailable."
            )

        return deepcopy(authorization)

    def retrieval_provider(request, *, live):

        calls.append("ds2")

        assert live is True

        # Confirm that the exact authorized request reaches DS2.
        assert canonical_fingerprint(request) == (
            authorization["expected_ds2_request_sha256"]
        )

        return deepcopy(response)

    return StrictDS4E2EOrchestrator(
        manifest_provider=manifest_provider,
        review_verifier=make_reference_backend(reviews),
        correlation_provider=make_correlation_provider(
            manifest,
            calls,
        ),
        retrieval_provider=retrieval_provider,
        ds2_authorization_provider=(
            authorization_provider
            if authorization_enabled
            else None
        ),
    )


def test_authorized_live_execution(live_inputs):
    """Execute retrieval only after independent authorization."""

    inputs, manifest, reviews, response = live_inputs

    calls = []

    result = make_pipeline(
        manifest,
        reviews,
        response,
        calls,
    ).run_live(**deepcopy(inputs))

    assert calls == [
        "manifest",
        "correlation",
        "authorization",
        "ds2",
    ]

    context = result["ds2_authorization_context"]

    for field in (
        "backend_trust_checks_passed",
        "retrieval_scope_authorized",
        "independent_reference_matched",
        "request_contracts_validated",
        "reference_dates_consistent",
    ):

        assert context[field] is True

    assert result["ds2_retrieval_provider_invoked"] is True


def test_prepared_mode_without_authorization(live_inputs):
    """Preserve prepared execution without a DS2 authorization provider."""

    inputs, manifest, reviews, response = deepcopy(
        live_inputs
    )

    inputs.pop("ds2_request")

    calls = []

    result = make_pipeline(
        manifest,
        reviews,
        response,
        calls,
        authorization_enabled=False,
    ).run(**inputs)

    assert calls == [
        "manifest",
        "correlation",
    ]

    assert "ds2_authorization_context" not in result

    assert result["ds2_live_execution_performed"] is False


@pytest.mark.parametrize(
    "scenario",
    [
        "missing_provider",
        "backend_failure",
        "unauthenticated_actor",
        "unauthorized_actor",
        "expired_authorization",
        "scope_denied",
        "foreign_case",
        "foreign_ds4_request",
        "foreign_ds2_request",
        "invalid_ds4_digest",
        "invalid_ds2_digest",
        "modified_query",
        "modified_language",
        "modified_top_k",
        "modified_sector",
        "modified_worker_category",
        "modified_ds4_party",
        "modified_reference_dates",
    ],
)
def test_unauthorized_retrieval_blocks_pipeline(
    live_inputs, monkeypatch, scenario
):
    """Reject authorization failures before retrieval or analysis."""

    inputs, manifest, reviews, response = deepcopy(
        live_inputs
    )

    decision = manifest.ds2_authorization_decision

    retrieval = inputs["ds2_request"]

    request = inputs["request"]

    if scenario == "unauthenticated_actor":

        decision["actor_authenticated"] = False

    elif scenario == "unauthorized_actor":

        decision["actor_authorized"] = False

    elif scenario == "expired_authorization":

        decision["authorization_current"] = False

    elif scenario == "scope_denied":

        decision["retrieval_scope_authorized"] = False

    elif scenario == "foreign_case":

        decision["case_id"] = "OTHER"

    elif scenario == "foreign_ds4_request":

        decision["request_id"] = "OTHER"

    elif scenario == "foreign_ds2_request":

        decision["ds2_request_id"] = "OTHER"

    elif scenario in (
        "invalid_ds4_digest",
        "invalid_ds2_digest",
    ):

        field = (
            "expected_ds4_request_sha256"
            if scenario == "invalid_ds4_digest"
            else "expected_ds2_request_sha256"
        )

        digest = decision[field]

        decision[field] = (
            ("0" if digest[0] != "0" else "1")
            + digest[1:]
        )

    elif scenario == "modified_query":

        retrieval["query"] += " Unauthorized query."

    elif scenario == "modified_language":

        retrieval["lang"] = (
            "ar" if retrieval["lang"] == "fr" else "fr"
        )

    elif scenario == "modified_top_k":

        retrieval["top_k"] = (
            20 if retrieval.get("top_k") != 20 else 10
        )

    elif scenario == "modified_sector":

        retrieval["sector"] = "banques"

    elif scenario == "modified_worker_category":

        retrieval["worker_category"] = "execution"

    elif scenario == "modified_ds4_party":

        # Modify an existing non-identifying party label.
        request["parties"][0]["name"] += " MODIFIED"

    elif scenario == "modified_reference_dates":

        reference_date = (
            "2026-04-01"
            if request.get("reference_date") != "2026-04-01"
            else "2026-05-01"
        )

        request["reference_date"] = reference_date
        retrieval["reference_date"] = reference_date

    calls = []

    def forbidden_component(*args, **kwargs):

        calls.append("forbidden_component")

        raise AssertionError(
            "Execution reached after authorization failure."
        )

    for component in (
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

    pipeline = make_pipeline(
        manifest,
        reviews,
        response,
        calls,
        authorization_enabled=(
            scenario != "missing_provider"
        ),
        failing_authorization=(
            scenario == "backend_failure"
        ),
    )

    with pytest.raises(ValueError):

        pipeline.run_live(**inputs)

    expected = [
        "manifest",
        "correlation",
    ]

    if scenario != "missing_provider":

        expected.append("authorization")

    assert calls == expected


@pytest.mark.parametrize(
    "scenario",
    [
        "invalid_version",
        "false_authorization",
        "false_independent_reference",
        "false_contract_validation",
        "foreign_case",
        "foreign_request",
        "foreign_retrieval",
        "modified_ds4_fingerprint",
        "modified_ds2_fingerprint",
        "false_execution_claim",
        "false_legal_applicability_claim",
        "false_authenticity_claim",
        "false_lawyer_validation_claim",
        "automatic_legal_conclusion",
    ],
)
def test_defective_authorization_resolution(
    live_inputs, monkeypatch, scenario
):
    """Reject defective authorization results at the E2E boundary."""

    inputs, manifest, reviews, response = deepcopy(
        live_inputs
    )

    original = orchestration.authorize_ds2_retrieval

    def defective_resolution(*args, **kwargs):

        result = original(*args, **kwargs)

        changes = {
            "invalid_version": (
                "resolution_version", "INVALID"
            ),
            "false_authorization": (
                "retrieval_scope_authorized", False
            ),
            "false_independent_reference": (
                "independent_reference_matched", False
            ),
            "false_contract_validation": (
                "request_contracts_validated", False
            ),
            "foreign_case": (
                "case_id", "OTHER"
            ),
            "foreign_request": (
                "request_id", "OTHER"
            ),
            "foreign_retrieval": (
                "ds2_request_id", "OTHER"
            ),
            "modified_ds4_fingerprint": (
                "ds4_request_sha256", "INVALID"
            ),
            "modified_ds2_fingerprint": (
                "ds2_request_sha256", "INVALID"
            ),
            "false_execution_claim": (
                "retrieval_execution_performed", True
            ),
            "false_legal_applicability_claim": (
                "legal_applicability_verified", True
            ),
            "false_authenticity_claim": (
                "official_authenticity_confirmed", True
            ),
            "false_lawyer_validation_claim": (
                "lawyer_validated", True
            ),
            "automatic_legal_conclusion": (
                "legal_conclusion", "INVALID"
            ),
        }

        field, value = changes[scenario]

        result[field] = value

        return result

    monkeypatch.setattr(
        orchestration,
        "authorize_ds2_retrieval",
        defective_resolution,
    )

    calls = []

    def forbidden_component(*args, **kwargs):

        calls.append("forbidden_component")

        raise AssertionError("Unauthorized execution.")

    monkeypatch.setattr(
        orchestration,
        "prepare_e2e_ds2_sources",
        forbidden_component,
    )

    monkeypatch.setattr(
        orchestration,
        "analyze_case_v1",
        forbidden_component,
    )

    pipeline = make_pipeline(
        manifest,
        reviews,
        response,
        calls,
    )

    with pytest.raises(ValueError):

        pipeline.run_live(**inputs)

    assert calls == [
        "manifest",
        "correlation",
        "authorization",
    ]


def test_authorization_metadata_minimization(live_inputs):
    """Expose only approved authorization metadata."""

    inputs, manifest, reviews, response = live_inputs

    result = make_pipeline(
        manifest,
        reviews,
        response,
        [],
    ).run_live(**deepcopy(inputs))

    context = result["ds2_authorization_context"]

    assert set(context) == {
        "resolution_version",
        "ds2_request_id",
        "authorization_origin",
        "backend_trust_checks_passed",
        "retrieval_scope_authorized",
        "independent_reference_matched",
        "request_contracts_validated",
        "reference_dates_consistent",
        "explicit_reference_date_available",
        "legal_applicability_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
        "legal_conclusion",
    }

    for field in (
        "legal_applicability_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
    ):

        assert context[field] is False

    assert context["legal_conclusion"] is None


def test_authorized_source_snapshot_isolation(live_inputs):
    """Preserve original input and authorization references."""

    inputs, manifest, reviews, response = live_inputs

    snapshot = deepcopy(inputs)

    authorization = deepcopy(
        manifest.ds2_authorization_decision
    )

    make_pipeline(
        manifest,
        reviews,
        response,
        [],
    ).run_live(**inputs)

    assert inputs == snapshot

    assert manifest.ds2_authorization_decision == authorization


@pytest.mark.parametrize(
    "provider",
    [True, "invalid", 123],
)
def test_invalid_authorization_configuration(
    live_inputs, provider
):
    """Reject invalid application dependency configuration."""

    _, manifest, reviews, _ = live_inputs

    with pytest.raises(
        ValueError,
        match="Invalid DS2 authorization provider configuration",
    ):

        StrictDS4E2EOrchestrator(
            manifest_provider=lambda **scope: deepcopy(manifest),
            review_verifier=make_reference_backend(reviews),
            ds2_authorization_provider=provider,
        )
