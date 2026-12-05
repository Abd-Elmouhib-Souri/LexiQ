"""Permanent qualification of trusted DS3/DS5 salary correlation."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_v1_e2e_salary_correlation import (
    correlation_inputs,
    e2e_inputs,
    mixed_inputs,
    multi_reviewed_inputs,
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
)

from src.track_a_legal.v1_e2e_salary_correlation import (
    validate_salary_correlation,
)

from src.track_a_legal.v1_e2e_salary_correlation_provider import (
    SalaryCorrelationTrustError,
    resolve_salary_correlation,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


@pytest.fixture
def trusted_correlation_inputs(correlation_inputs):
    """Create a reference independent of later input mutations."""

    args = deepcopy(correlation_inputs)

    correlation = validate_salary_correlation(**args)

    manifest = args.pop("correlation_manifest")

    decision = {
        "provider_response_version": (
            "ds4_salary_correlation_provider.v1"
        ),
        "case_id": args["request"]["case_id"],
        "request_id": args["request"]["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "associations_current": True,
        "correlation_manifest": deepcopy(manifest),
        "expected_correlation_sha256": (
            canonical_fingerprint(correlation)
        ),
    }

    return args, decision


def make_provider(decision, calls=None):
    """Return a fixed independently stored test reference."""

    stored_decision = deepcopy(decision)

    def provider(**scope):

        if calls is not None:
            calls.append(deepcopy(scope))

        return deepcopy(stored_decision)

    return provider


def resolve(args, decision):
    """Execute the trusted correlation boundary."""

    return resolve_salary_correlation(
        **args,
        correlation_provider=make_provider(decision),
    )


def test_successful_trusted_correlation(
    trusted_correlation_inputs
):
    """Validate the complete independently stored correlation."""

    args, decision = trusted_correlation_inputs

    result = resolve(args, decision)

    assert result["resolution_version"] == (
        "ds4_salary_correlation_resolution.v1"
    )

    assert result["backend_trust_checks_passed"] is True
    assert result["correlation_consistency_validated"] is True
    assert result["independent_reference_matched"] is True

    assert result["salary_exchange_count"] == 9
    assert result["document_linked_count"] == 1
    assert result["independent_simulation_count"] == 8

    assert result["correlation_sha256"] == (
        decision["expected_correlation_sha256"]
    )

    assert result["correlation_origin"] == (
        "configured_backend_provider"
    )


def test_provider_receives_only_scope(
    trusted_correlation_inputs
):
    """Never send source content to construct the reference."""

    args, decision = trusted_correlation_inputs

    calls = []

    resolve_salary_correlation(
        **args,
        correlation_provider=make_provider(decision, calls),
    )

    assert calls == [{
        "case_id": args["request"]["case_id"],
        "request_id": args["request"]["request_id"],
    }]


def test_complete_reference_fingerprint(
    trusted_correlation_inputs
):
    """Bind the entire normalized correlation result."""

    args, decision = trusted_correlation_inputs

    result = resolve(args, decision)

    assert canonical_fingerprint(
        result["correlation"]
    ) == decision["expected_correlation_sha256"]


def test_legal_safety(trusted_correlation_inputs):
    """Backend reference matching is not official legal proof."""

    args, decision = trusted_correlation_inputs

    result = resolve(args, decision)

    for field in (
        "association_authenticated",
        "temporal_business_consistency_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
    ):
        assert result[field] is False

    assert result["salary_debt"] is None
    assert result["legal_conclusion"] is None


@pytest.mark.parametrize("provider", [None, True, "provider"])
def test_missing_trusted_provider(
    trusted_correlation_inputs, provider
):
    """Require trusted application configuration."""

    args, _ = trusted_correlation_inputs

    with pytest.raises(SalaryCorrelationTrustError):

        resolve_salary_correlation(
            **args,
            correlation_provider=provider,
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("request", []),
        ("ds3_documents", None),
        ("ds5_exchanges", None),
    ],
)
def test_invalid_input_before_backend(
    trusted_correlation_inputs, field, value
):
    """Reject malformed source collections before backend access."""

    args, decision = deepcopy(trusted_correlation_inputs)

    args[field] = value

    calls = []

    with pytest.raises(ValueError):

        resolve_salary_correlation(
            **args,
            correlation_provider=make_provider(
                decision, calls
            ),
        )

    assert calls == []


@pytest.mark.parametrize(
    "scenario",
    [
        "invalid_response",
        "wrong_version",
        "missing_field",
        "unexpected_field",
        "unauthenticated_actor",
        "unauthorized_actor",
        "stale_associations",
        "numeric_authentication",
        "numeric_authorization",
        "numeric_current_indicator",
        "foreign_case",
        "foreign_request",
        "invalid_manifest",
        "invalid_digest_type",
        "invalid_digest_length",
        "invalid_digest_characters",
        "uppercase_digest",
        "different_digest",
    ],
)
def test_reject_untrusted_backend_decision(
    trusted_correlation_inputs, scenario
):
    """Reject malformed, unauthorized or inconsistent references."""

    args, decision = deepcopy(trusted_correlation_inputs)

    if scenario == "invalid_response":
        decision = []

    elif scenario == "wrong_version":
        decision["provider_response_version"] = "INVALID"

    elif scenario == "missing_field":
        decision.pop("expected_correlation_sha256")

    elif scenario == "unexpected_field":
        decision["unexpected"] = True

    elif scenario == "unauthenticated_actor":
        decision["actor_authenticated"] = False

    elif scenario == "unauthorized_actor":
        decision["actor_authorized"] = False

    elif scenario == "stale_associations":
        decision["associations_current"] = False

    elif scenario == "numeric_authentication":
        decision["actor_authenticated"] = 1

    elif scenario == "numeric_authorization":
        decision["actor_authorized"] = 1

    elif scenario == "numeric_current_indicator":
        decision["associations_current"] = 1

    elif scenario == "foreign_case":
        decision["case_id"] = "OTHER"

    elif scenario == "foreign_request":
        decision["request_id"] = "OTHER"

    elif scenario == "invalid_manifest":
        decision["correlation_manifest"] = []

    elif scenario == "invalid_digest_type":
        decision["expected_correlation_sha256"] = 123

    elif scenario == "invalid_digest_length":
        decision["expected_correlation_sha256"] = "a" * 63

    elif scenario == "invalid_digest_characters":
        decision["expected_correlation_sha256"] = "z" * 64

    elif scenario == "uppercase_digest":
        decision["expected_correlation_sha256"] = "A" * 64

    elif scenario == "different_digest":

        original = decision["expected_correlation_sha256"]

        decision["expected_correlation_sha256"] = (
            ("0" if original[0] != "0" else "1")
            + original[1:]
        )

    with pytest.raises(SalaryCorrelationTrustError):
        resolve(args, decision)


@pytest.mark.parametrize(
    "scenario",
    [
        "modified_document_content",
        "modified_salary_request",
        "modified_salary_response",
        "linked_to_simulation",
        "simulation_to_linked",
    ],
)
def test_reject_valid_but_substituted_sources(
    trusted_correlation_inputs, scenario
):
    """Reject structural-valid substitutions against a fixed digest."""

    args, decision = deepcopy(trusted_correlation_inputs)

    manifest = decision["correlation_manifest"]

    linked = next(
        item
        for item in manifest["associations"]
        if item["association_mode"] == "document_linked"
    )

    simulation = next(
        item
        for item in manifest["associations"]
        if item["association_mode"] == "independent_simulation"
    )

    if scenario == "modified_document_content":

        linked_id = linked["document_ids"][0]

        document = next(
            item
            for item in args["ds3_documents"]
            if item["response"]["document_id"] == linked_id
        )

        # Correlation-only mutation preserving identifiers.
        document["response"]["correlation_test_marker"] = (
            "MODIFIED"
        )

    elif scenario == "modified_salary_request":

        request = args["ds5_exchanges"][0]["request"]

        request["lang"] = (
            "ar" if request["lang"] == "fr" else "fr"
        )

    elif scenario == "modified_salary_response":

        response = args["ds5_exchanges"][0]["response"]

        response["computed_by"] += ".modified"

    elif scenario == "linked_to_simulation":

        linked["association_mode"] = "independent_simulation"
        linked["subject_id"] = None
        linked["document_ids"] = []

    elif scenario == "simulation_to_linked":

        simulation["association_mode"] = "document_linked"
        simulation["subject_id"] = linked["subject_id"]
        simulation["document_ids"] = deepcopy(
            linked["document_ids"]
        )

    # Ensure the change is accepted structurally.
    # The independent fingerprint must provide the rejection.
    modified = validate_salary_correlation(
        **args,
        correlation_manifest=manifest,
    )

    assert canonical_fingerprint(modified) != (
        decision["expected_correlation_sha256"]
    )

    with pytest.raises(
        SalaryCorrelationTrustError,
        match="Salary correlation fingerprint mismatch",
    ):

        resolve(args, decision)


@pytest.mark.parametrize(
    "scenario",
    [
        "missing_salary",
        "missing_linked_document",
        "duplicate_salary",
        "duplicate_document",
        "missing_association",
        "foreign_manifest",
    ],
)
def test_reject_incomplete_or_inconsistent_coverage(
    trusted_correlation_inputs, scenario
):
    """Reject missing or duplicated association sources."""

    args, decision = deepcopy(trusted_correlation_inputs)

    manifest = decision["correlation_manifest"]

    if scenario == "missing_salary":
        args["ds5_exchanges"].pop()

    elif scenario == "missing_linked_document":

        linked = next(
            item
            for item in manifest["associations"]
            if item["association_mode"] == "document_linked"
        )

        linked_id = linked["document_ids"][0]

        args["ds3_documents"] = [
            item
            for item in args["ds3_documents"]
            if item["response"]["document_id"] != linked_id
        ]

    elif scenario == "duplicate_salary":

        args["ds5_exchanges"].append(
            deepcopy(args["ds5_exchanges"][0])
        )

    elif scenario == "duplicate_document":

        args["ds3_documents"].append(
            deepcopy(args["ds3_documents"][0])
        )

    elif scenario == "missing_association":
        manifest["associations"].pop()

    elif scenario == "foreign_manifest":
        manifest["case_id"] = "OTHER"

    with pytest.raises(ValueError):
        resolve(args, decision)


def test_backend_exception(trusted_correlation_inputs):
    """Fail closed if the trusted backend is unavailable."""

    args, _ = trusted_correlation_inputs

    calls = []

    def failing_provider(**scope):

        calls.append(deepcopy(scope))

        raise RuntimeError("Backend unavailable.")

    with pytest.raises(
        SalaryCorrelationTrustError,
        match="Trusted salary correlation retrieval failed",
    ):

        resolve_salary_correlation(
            **args,
            correlation_provider=failing_provider,
        )

    assert len(calls) == 1


def test_snapshot_before_backend_call(
    trusted_correlation_inputs
):
    """Isolate the source snapshot from external mutations."""

    args, decision = deepcopy(trusted_correlation_inputs)

    def mutating_provider(**scope):

        args["ds3_documents"].clear()
        args["ds5_exchanges"].clear()

        return deepcopy(decision)

    result = resolve_salary_correlation(
        **args,
        correlation_provider=mutating_provider,
    )

    assert result["salary_exchange_count"] == 9
    assert result["document_linked_count"] == 1

    assert args["ds3_documents"] == []
    assert args["ds5_exchanges"] == []


def test_input_output_isolation(
    trusted_correlation_inputs
):
    """Protect original sources and backend references."""

    snapshot = deepcopy(trusted_correlation_inputs)

    args, decision = trusted_correlation_inputs

    result = resolve(args, decision)

    result["correlation"]["associations"].clear()

    result["correlation_sha256"] = "MODIFIED"

    assert trusted_correlation_inputs == snapshot


def test_deterministic_reference(
    trusted_correlation_inputs
):
    """Produce stable results across identical calls."""

    args, decision = trusted_correlation_inputs

    first = resolve(args, decision)
    second = resolve(args, decision)

    assert first == second
