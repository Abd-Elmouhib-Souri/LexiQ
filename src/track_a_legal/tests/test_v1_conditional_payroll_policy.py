"""Permanent qualification of conditional execution routing."""

from copy import deepcopy

import pytest

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)

from src.track_a_legal.v1_conditional_payroll_policy import (
    resolve_conditional_execution_policy,
    ConditionalPayrollPolicyError,
)


@pytest.fixture
def policy_inputs():
    # Construire une reference backend synthetique independante.
    request = {
        "case_id": "CASE-CONDITIONAL-001",
        "request_id": "REQ-CONDITIONAL-001",
    }

    context = {
        "case_id": request["case_id"],
    }

    decision = {
        "policy_version":
            "ds4_conditional_execution_policy.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "policy_current": True,
        "conditional_context_required": True,
        "expected_request_sha256":
            canonical_fingerprint(request),
    }

    return request, context, decision


def resolve(request, context, decision):
    # Simuler une decision backend stockee independamment.
    stored = deepcopy(decision)

    return resolve_conditional_execution_policy(
        request=request,
        conditional_context=context,
        policy_provider=lambda **scope: deepcopy(stored),
    )


def test_required_context_accepted(policy_inputs):
    request, context, decision = policy_inputs
    before = deepcopy(policy_inputs)

    result = resolve(request, context, decision)

    assert result["conditional_context_required"] is True
    assert result["routing_consistency_validated"] is True
    assert result["backend_trust_checks_passed"] is True
    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None

    assert policy_inputs == before


def test_classic_execution_accepted(policy_inputs):
    # Preserver le parcours classique explicitement autorise.
    request, _, decision = policy_inputs

    decision["conditional_context_required"] = False

    result = resolve(request, None, decision)

    assert result["conditional_context_required"] is False
    assert result["routing_consistency_validated"] is True


@pytest.mark.parametrize("context", [None, {}, [], "invalid"])
def test_required_context_omission_rejected(policy_inputs, context):
    # Refuser toute omission du contexte obligatoire.
    request, _, decision = policy_inputs

    with pytest.raises(
        ConditionalPayrollPolicyError,
        match="Mandatory conditional payroll context missing",
    ):
        resolve(request, context, decision)


def test_unauthorized_context_injection(policy_inputs):
    # Refuser un contexte non autorise par le backend.
    request, context, decision = policy_inputs

    decision["conditional_context_required"] = False

    with pytest.raises(
        ConditionalPayrollPolicyError,
        match="Unexpected conditional payroll context",
    ):
        resolve(request, context, decision)


@pytest.mark.parametrize("field,value", [
    ("actor_authenticated", False),
    ("actor_authorized", False),
    ("policy_current", False),
    ("actor_authenticated", 1),
    ("conditional_context_required", "true"),
    ("conditional_context_required", 1),
    ("case_id", "foreign-case"),
    ("request_id", "foreign-request"),
    ("policy_version", "invalid"),
    ("expected_request_sha256", "0" * 64),
])
def test_invalid_policy_rejected(policy_inputs, field, value):
    request, context, decision = policy_inputs

    decision[field] = value

    with pytest.raises(ConditionalPayrollPolicyError):
        resolve(request, context, decision)


def test_missing_provider_rejected(policy_inputs):
    # Aucun fallback en absence de politique independante.
    request, context, _ = policy_inputs

    with pytest.raises(ConditionalPayrollPolicyError):
        resolve_conditional_execution_policy(
            request=request,
            conditional_context=context,
            policy_provider=None,
        )


def test_backend_failure_rejected(policy_inputs):
    request, context, _ = policy_inputs

    def provider(**scope):
        raise RuntimeError("Simulated backend failure")

    with pytest.raises(ConditionalPayrollPolicyError):
        resolve_conditional_execution_policy(
            request=request,
            conditional_context=context,
            policy_provider=provider,
        )


def test_modified_request_rejected(policy_inputs):
    # Conserver l'empreinte originale avant modification.
    request, context, decision = policy_inputs

    request["additional_data"] = "modified"

    with pytest.raises(
        ConditionalPayrollPolicyError,
        match="Conditional policy request integrity mismatch",
    ):
        resolve(request, context, decision)


def test_provider_scope_minimization(policy_inputs):
    request, context, decision = policy_inputs

    calls = []

    def provider(**scope):
        calls.append(deepcopy(scope))
        return deepcopy(decision)

    resolve_conditional_execution_policy(
        request=request,
        conditional_context=context,
        policy_provider=provider,
    )

    assert calls == [{
        "case_id": request["case_id"],
        "request_id": request["request_id"],
    }]

    print("BACKEND POLICY SCOPE: VALID")
    print("CONDITIONAL ROUTING: QUALIFIED")
