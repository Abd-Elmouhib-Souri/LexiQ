"""Permanent tests for the trusted E2E manifest provider."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_v1_e2e_coverage import (
    coverage_inputs,
)
from src.track_a_legal.v1_e2e_manifest_provider import (
    ManifestTrustError,
    resolve_e2e_coverage,
)


@pytest.fixture
def provider_inputs(coverage_inputs):
    """Store the expected manifest independently of submitted sources."""

    args = deepcopy(coverage_inputs)
    manifest = args.pop("expected_manifest")

    decision = {
        "provider_response_version": (
            "ds4_e2e_manifest_provider.v1"
        ),
        "case_id": manifest["case_id"],
        "request_id": manifest["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "manifest_current": True,
        "manifest": manifest,
    }

    return args, decision


def make_provider(decision, calls=None):
    """Simulate an independently stored backend reference."""

    def provider(**scope):

        if calls is not None:
            calls.append(deepcopy(scope))

        return deepcopy(decision)

    return provider


def test_trusted_manifest_resolution(provider_inputs):
    """Resolve and validate an independently stored manifest."""

    args, decision = provider_inputs

    result = resolve_e2e_coverage(
        **args,
        manifest_provider=make_provider(decision),
    )

    assert result["resolution_version"] == (
        "ds4_e2e_coverage_resolution.v1"
    )

    assert result["case_id"] == "CASE-624"
    assert result["request_id"] == "REQUEST-624"

    assert result["manifest_origin"] == (
        "configured_backend_provider"
    )

    assert result["backend_trust_checks_passed"] is True
    assert result["coverage_validated"] is True

    assert result["expected_manifest"] == decision["manifest"]

    assert result["coverage"]["ds3_document_count"] == 2
    assert result["coverage"]["ds5_exchange_count"] == 2


def test_provider_receives_only_scope(provider_inputs):
    """Never disclose supplied source collections to the provider."""

    args, decision = provider_inputs

    calls = []

    resolve_e2e_coverage(
        **args,
        manifest_provider=make_provider(decision, calls),
    )

    assert calls == [{
        "case_id": "CASE-624",
        "request_id": "REQUEST-624",
    }]


def test_no_implicit_authenticity(provider_inputs):
    """Do not confuse backend trust with documentary authenticity."""

    args, decision = provider_inputs

    result = resolve_e2e_coverage(
        **args,
        manifest_provider=make_provider(decision),
    )

    for context in (result, result["coverage"]):

        assert context["manifest_authenticity_verified"] is False
        assert context["official_authenticity_confirmed"] is False
        assert context["lawyer_validated"] is False
        assert context["legal_conclusion"] is None


@pytest.mark.parametrize(
    "mode",
    ["empty", "documents_only", "salary_only"],
)
def test_explicit_empty_coverage(provider_inputs, mode):
    """Accept empty sources only when independently expected."""

    args, decision = deepcopy(provider_inputs)

    manifest = decision["manifest"]

    if mode in ("empty", "salary_only"):

        manifest["expected_ds3_document_ids"] = []
        args["ds3_documents"] = []

    if mode in ("empty", "documents_only"):

        manifest["expected_ds5_request_ids"] = []
        args["ds5_exchanges"] = []

    result = resolve_e2e_coverage(
        **args,
        manifest_provider=make_provider(decision),
    )

    assert result["coverage_validated"] is True

    assert result["coverage"]["ds3_document_count"] == len(
        args["ds3_documents"]
    )

    assert result["coverage"]["ds5_exchange_count"] == len(
        args["ds5_exchanges"]
    )


@pytest.mark.parametrize(
    "scenario",
    [
        "missing_provider",
        "invalid_provider",
        "provider_exception",
        "null_response",
        "invalid_response",
        "missing_field",
        "extra_field",
        "wrong_version",
        "unauthenticated_actor",
        "unauthorized_actor",
        "stale_manifest",
        "numeric_authentication",
        "truthy_authorization",
        "numeric_current_status",
        "foreign_case",
        "foreign_request",
        "invalid_manifest",
        "missing_manifest",
        "injected_authenticity",
        "injected_legal_conclusion",
    ],
)
def test_reject_untrusted_provider(
    provider_inputs, scenario
):
    """Reject invalid backend decisions before coverage validation."""

    args, decision = deepcopy(provider_inputs)

    if scenario == "missing_provider":
        provider = None

    elif scenario == "invalid_provider":
        provider = True

    else:

        def provider(**scope):

            result = deepcopy(decision)

            if scenario == "provider_exception":
                raise RuntimeError("Backend unavailable")

            if scenario == "null_response":
                return None

            if scenario == "invalid_response":
                return True

            if scenario == "missing_field":
                result.pop("actor_authorized")

            elif scenario == "extra_field":
                result["unexpected"] = True

            elif scenario == "wrong_version":
                result["provider_response_version"] = "v999"

            elif scenario == "unauthenticated_actor":
                result["actor_authenticated"] = False

            elif scenario == "unauthorized_actor":
                result["actor_authorized"] = False

            elif scenario == "stale_manifest":
                result["manifest_current"] = False

            elif scenario == "numeric_authentication":
                result["actor_authenticated"] = 1

            elif scenario == "truthy_authorization":
                result["actor_authorized"] = "true"

            elif scenario == "numeric_current_status":
                result["manifest_current"] = 1

            elif scenario == "foreign_case":
                result["case_id"] = "OTHER"

            elif scenario == "foreign_request":
                result["request_id"] = "OTHER"

            elif scenario == "invalid_manifest":
                result["manifest"] = []

            elif scenario == "missing_manifest":
                result["manifest"] = None

            elif scenario == "injected_authenticity":
                result["manifest_authenticity_verified"] = True

            elif scenario == "injected_legal_conclusion":
                result["legal_conclusion"] = "Unauthorized"

            return result

    snapshot = deepcopy(args)

    with pytest.raises(ManifestTrustError):

        resolve_e2e_coverage(
            **args,
            manifest_provider=provider,
        )

    assert args == snapshot


@pytest.mark.parametrize(
    "scenario,error",
    [
        ("missing_document", "Missing expected DS3 documents"),
        ("missing_exchange", "Missing expected DS5 exchanges"),
        ("missing_all_sources", "Missing expected DS3 documents"),
        ("unexpected_document", "Unexpected DS3 documents"),
        ("unexpected_exchange", "Unexpected DS5 exchanges"),
        ("foreign_manifest_case", "E2E manifest case_id mismatch"),
        ("foreign_manifest_request", "E2E manifest request_id mismatch"),
        ("invalid_manifest_version", "Unsupported E2E coverage manifest version"),
        ("duplicate_document", "Duplicate supplied DS3 document identifier"),
        ("duplicate_exchange", "Duplicate supplied DS5 request identifier"),
        ("omitted_document_and_facts", "Missing expected DS3 documents"),
    ],
)
def test_independent_coverage_rejection(
    provider_inputs, scenario, error
):
    """Prevent source manipulation from changing expected coverage."""

    args, decision = deepcopy(provider_inputs)

    manifest = decision["manifest"]
    documents = args["ds3_documents"]
    exchanges = args["ds5_exchanges"]

    if scenario == "missing_document":
        documents.pop()

    elif scenario == "missing_exchange":
        exchanges.pop()

    elif scenario == "missing_all_sources":
        documents.clear()
        exchanges.clear()

    elif scenario == "unexpected_document":

        extra = deepcopy(documents[0])
        extra["response"]["document_id"] = "DOC-999"
        documents.append(extra)

    elif scenario == "unexpected_exchange":

        extra = deepcopy(exchanges[0])
        extra["request"]["request_id"] = "SALARY-999"
        extra["response"]["request_id"] = "SALARY-999"
        exchanges.append(extra)

    elif scenario == "foreign_manifest_case":
        manifest["case_id"] = "OTHER"

    elif scenario == "foreign_manifest_request":
        manifest["request_id"] = "OTHER"

    elif scenario == "invalid_manifest_version":
        manifest["manifest_version"] = "v999"

    elif scenario == "duplicate_document":
        documents.append(deepcopy(documents[0]))

    elif scenario == "duplicate_exchange":
        exchanges.append(deepcopy(exchanges[0]))

    elif scenario == "omitted_document_and_facts":
        documents.pop()
        args["request"]["document_facts"] = []

    snapshot = deepcopy(args)

    with pytest.raises(ValueError, match=error):

        resolve_e2e_coverage(
            **args,
            manifest_provider=make_provider(decision),
        )

    assert args == snapshot


@pytest.mark.parametrize(
    "field,invalid_value",
    [
        ("request", []),
        ("ds3_documents", {}),
        ("ds5_exchanges", None),
    ],
)
def test_invalid_inputs_never_reach_provider(
    provider_inputs, field, invalid_value
):
    """Reject malformed inputs before backend invocation."""

    args, decision = deepcopy(provider_inputs)

    args[field] = invalid_value

    calls = []

    with pytest.raises(ManifestTrustError):

        resolve_e2e_coverage(
            **args,
            manifest_provider=make_provider(decision, calls),
        )

    assert calls == []


def test_provider_output_isolation(provider_inputs):
    """Protect backend reference records and source inputs."""

    args, decision = provider_inputs

    snapshot = deepcopy(args)
    decision_snapshot = deepcopy(decision)

    def provider(**scope):
        return decision

    result = resolve_e2e_coverage(
        **args,
        manifest_provider=provider,
    )

    result["expected_manifest"][
        "expected_ds3_document_ids"
    ].clear()

    result["coverage"]["ds5_request_ids"].clear()

    assert args == snapshot
    assert decision == decision_snapshot


def test_source_snapshot_before_backend(provider_inputs):
    """Prevent backend-side source mutation from bypassing coverage."""

    args, decision = deepcopy(provider_inputs)

    def provider(**scope):

        # Simulate an external mutation after input snapshotting.
        args["ds3_documents"].clear()

        return deepcopy(decision)

    result = resolve_e2e_coverage(
        **args,
        manifest_provider=provider,
    )

    assert result["coverage"]["ds3_document_count"] == 2
    assert result["coverage_validated"] is True
    assert args["ds3_documents"] == []
