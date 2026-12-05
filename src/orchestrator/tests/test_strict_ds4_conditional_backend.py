"""Security qualification of the conditional DS1 backend."""

from copy import deepcopy
from dataclasses import replace

from src.track_a_legal.tests.test_v1_e2e_live_pipeline import (
    live_inputs, e2e_inputs, mixed_inputs, multi_reviewed_inputs, multi_context_inputs,
    context_inputs, pipeline_inputs, retrieval_inputs,
)

from src.track_a_legal.tests.conftest import valid_ds2_response

import pytest

from src.orchestrator.strict_ds4_backend import BackendTrustError
from src.orchestrator.tests.test_strict_ds4_backend import (
    backend_case,
    live_inputs,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


def scope(backend):
    """Return the authorized execution scope."""
    return {
        "case_id": backend.case_id,
        "request_id": backend.request_id,
    }


# Qualify the explicit nonconditional policy.
def test_explicit_nonconditional_policy(backend_case):
    backend, _, _, record = backend_case

    policy = backend.conditional_policy(**scope(backend))

    assert policy["conditional_context_required"] is False
    assert policy["actor_authenticated"] is True
    assert policy["actor_authorized"] is True
    assert policy["policy_current"] is True

    assert policy["expected_request_sha256"] == (
        canonical_fingerprint(record.inputs["request"])
    )


# Reject missing and incorrectly typed policies.
@pytest.mark.parametrize("required", [None, 0, 1, "false", "true"])
def test_invalid_backend_policy(backend_case, required):
    backend, state, _, record = backend_case

    invalid = replace(
        record,
        conditional_context_required=required,
    )

    backend.load_record = lambda **_: deepcopy(invalid)

    with pytest.raises(
        BackendTrustError,
        match="Explicit server conditional policy required",
    ):
        backend.run(live=True)

    assert "retrieval" not in state["calls"]


# Reject omission of mandatory conditional context.
@pytest.mark.parametrize("context", [None, {}, [], False])
def test_mandatory_context_missing(backend_case, context):
    backend, state, _, record = backend_case

    invalid = replace(
        record,
        conditional_context_required=True,
    )

    invalid.inputs["conditional_payroll_context"] = context
    backend.load_record = lambda **_: deepcopy(invalid)

    with pytest.raises(
        BackendTrustError,
        match="Mandatory server conditional context missing",
    ):
        backend.run(live=True)

    assert "retrieval" not in state["calls"]


# Reject unauthorized context injection.
@pytest.mark.parametrize("context", [{}, {"injected": True}, []])
def test_unauthorized_context(backend_case, context):
    backend, state, _, record = backend_case

    invalid = deepcopy(record)
    invalid.inputs["conditional_payroll_context"] = context

    backend.load_record = lambda **_: deepcopy(invalid)

    with pytest.raises(
        BackendTrustError,
        match="Unexpected server conditional context",
    ):
        backend.run(live=True)

    assert "retrieval" not in state["calls"]


# Prevent direct context retrieval under a nonconditional policy.
def test_context_provider_requires_authorization(backend_case):
    backend, _, _, _ = backend_case

    with pytest.raises(
        BackendTrustError,
        match="Conditional execution not authorized",
    ):
        backend.conditional_context(**scope(backend))


# Reject cross-case and cross-request provider calls.
@pytest.mark.parametrize("provider", [
    "conditional_policy",
    "conditional_context",
])
@pytest.mark.parametrize("field", ["case_id", "request_id"])
def test_provider_scope_mismatch(backend_case, provider, field):
    backend, _, _, _ = backend_case

    arguments = scope(backend)
    arguments[field] = "FOREIGN"

    with pytest.raises(
        BackendTrustError,
        match="Execution scope mismatch",
    ):
        getattr(backend, provider)(**arguments)


# Require current authorization for both providers.
@pytest.mark.parametrize("provider", [
    "conditional_policy",
    "conditional_context",
])
def test_provider_requires_current_authorization(
    backend_case,
    provider,
):
    backend, state, _, _ = backend_case
    state["authorized"] = False

    with pytest.raises(
        BackendTrustError,
        match="Current case authorization required",
    ):
        getattr(backend, provider)(**scope(backend))


# Reject revoked records for both providers.
@pytest.mark.parametrize("provider", [
    "conditional_policy",
    "conditional_context",
])
def test_provider_rejects_revocation(backend_case, provider):
    backend, _, store, record = backend_case

    store.revoke(
        organization_id=record.owner[0],
        **scope(backend),
    )

    with pytest.raises(BackendTrustError):
        getattr(backend, provider)(**scope(backend))


from src.orchestrator.models import UserIdentity
from src.orchestrator.strict_ds4_backend import (
    AuthenticatedSession,
    MemoryExecutionStore,
    ServerExecutionRecord,
    TrustedDS4Backend,
)
from src.track_a_legal.tests.test_v1_e2e_conditional_positive import (
    coherent_e2e_inputs,
    positive_backend,
)


@pytest.fixture
def conditional_server_case(positive_backend, retrieval_inputs):
    """Build coherent synthetic references in the actual server store."""

    arguments, coverage, correlation, _, _, _ = deepcopy(
        positive_backend
    )

    ds2_inputs, ds2_response = deepcopy(retrieval_inputs)

    request = arguments["request"]
    ds2_request = ds2_inputs["ds2_request"]

    # Aligner la recherche DS2 sur la requete originale.
    ds2_request["reference_date"] = request.get("reference_date")
    request["legal_sources"] = []
    arguments["ds2_request"] = ds2_request

    reviewed = next(
        document for document in arguments["ds3_documents"]
        if document["review_mode"] == "reviewed"
    )

    review = reviewed["review_scope"]

    actor = UserIdentity(
        review["organization_id"],
        review["user_id"],
        review["role"],
        frozenset({request["case_id"]}),
    )

    session = AuthenticatedSession(
        actor, "v9-conditional-session", 200.0
    )

    record = ServerExecutionRecord(
        owner=(actor.organization_id, actor.user_id, actor.role),
        session_id=session.session_id,
        expires_at=190.0,
        inputs=deepcopy(arguments),
        coverage_manifest=deepcopy(coverage["manifest"]),
        correlation_manifest=deepcopy(
            correlation["correlation_manifest"]
        ),
        conditional_context_required=True,
    )

    store = MemoryExecutionStore()
    store.save(record)

    calls = []

    # Simuler uniquement les dependances externes du serveur.
    def retrieval(request, *, live):
        assert live is True
        assert request == ds2_request
        calls.append("retrieval")
        return deepcopy(ds2_response)

    backend = TrustedDS4Backend(
        case_id=request["case_id"],
        request_id=request["request_id"],
        authenticate=lambda: session,
        authorize=lambda **_: True,
        load_record=store.load,
        retrieval=retrieval,
        clock=lambda: 100.0,
    )

    return backend, store, record, calls, correlation


def test_conditional_server_provider_fingerprints(
    conditional_server_case,
):
    backend, _, record, _, correlation = conditional_server_case

    policy = backend.conditional_policy(**scope(backend))
    decision = backend.conditional_context(**scope(backend))

    assert policy["conditional_context_required"] is True

    request_hash = canonical_fingerprint(record.inputs["request"])

    assert policy["expected_request_sha256"] == request_hash
    assert decision["expected_request_sha256"] == request_hash

    assert decision["expected_context_sha256"] == (
        canonical_fingerprint(
            record.inputs["conditional_payroll_context"]
        )
    )

    assert decision["expected_salary_correlation_sha256"] == (
        correlation["expected_correlation_sha256"]
    )


@pytest.mark.parametrize("live", [False, True])
def test_complete_conditional_server_pipeline(
    conditional_server_case,
    live,
):
    backend, store, record, calls, _ = conditional_server_case

    before = deepcopy(record)

    # Executer le backend DS1 et les vrais validateurs DS4.
    result = backend.run(live=live)

    assert result["pipeline_status"] == "preparatory"

    expected = record.inputs["conditional_payroll_context"]

    s7 = result["deliverable_s7"]
    s8 = result["report_s8"]

    for report in (s7, s8):
        assert report["conditional_payroll_context"] == expected
        assert report["lawyer_validated"] is False
        assert report["legal_conclusion"] is None

    # Verifier la coherence des trois contextes S7/S8.
    for field in (
        "ds3_document_context",
        "ds5_salary_context",
        "conditional_payroll_context",
    ):
        assert canonical_fingerprint(s7[field]) == (
            canonical_fingerprint(s8[field])
        )

    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None

    if live:
        assert calls == ["retrieval"]
        assert result["ds2_retrieval_provider_invoked"] is True
        assert result["ds2_live_execution_performed"] is False
    else:
        assert calls == []

    # Verifier la preservation du snapshot serveur.
    saved = store.load(
        organization_id=record.owner[0],
        **scope(backend),
    )

    assert saved == before
    assert record == before


@pytest.mark.parametrize("change", [
    "context",
    "policy_and_context",
    "salary_correlation",
    "request",
])
def test_v9_conditional_snapshot_mutation(
    conditional_server_case,
    change,
):
    """Reject changes to previously loaded server references."""
    backend, _, record, calls, _ = conditional_server_case

    # Etablir l empreinte du snapshot original.
    backend.conditional_policy(**scope(backend))

    changed = deepcopy(record)

    if change == "context":
        changed.inputs["conditional_payroll_context"][
            "case_id"
        ] = "ALTERED"

    elif change == "policy_and_context":
        changed = replace(
            changed,
            conditional_context_required=False,
        )
        changed.inputs["conditional_payroll_context"] = None

    elif change == "salary_correlation":
        changed.correlation_manifest["associations"].clear()

    elif change == "request":
        changed.inputs["request"]["reference_date"] = "2020-01-01"

    backend.load_record = lambda **_: deepcopy(changed)

    with pytest.raises(
        BackendTrustError,
        match="Server execution changed during use",
    ):
        backend.run(live=True)

    assert calls == []


@pytest.mark.parametrize("live", [False, True])
def test_v9_cached_result_cannot_bypass_policy(
    conditional_server_case,
    live,
):
    """Revalidate the server snapshot before returning cached results."""
    backend, _, record, calls, _ = conditional_server_case

    # Produire un premier resultat valide.
    result = backend.run(live=live)
    assert result["pipeline_status"] == "preparatory"

    before_calls = deepcopy(calls)

    # Simuler une modification du plan apres execution.
    changed = replace(
        deepcopy(record),
        conditional_context_required=False,
    )
    changed.inputs["conditional_payroll_context"] = None

    backend.load_record = lambda **_: deepcopy(changed)

    # Un resultat en cache ne doit jamais contourner la politique.
    with pytest.raises(
        BackendTrustError,
        match="Server execution changed during use",
    ):
        backend.run(live=live)

    assert calls == before_calls
