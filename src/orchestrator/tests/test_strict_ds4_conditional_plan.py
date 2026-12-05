"""Qualification of explicit server-side conditional routing."""

from copy import deepcopy

import pytest

from src.orchestrator.strict_ds4_backend import BackendTrustError
from src.orchestrator.strict_ds4_conditional_plan import (
    validate_server_conditional_plan,
)


@pytest.fixture
def plan():
    """Minimal synthetic server plan for routing validation."""
    return {
        "expected_ds3_document_ids": ["DOC-001"],
        "expected_ds5_request_ids": ["SAL-001"],
        "correlation_manifest": {"case_id": "CASE-001"},
        "conditional_context_required": True,
        "conditional_payroll_context": {"case_id": "CASE-001"},
    }


# Accept explicit conditional and non-conditional routing.
@pytest.mark.parametrize("required", [True, False])
def test_valid_explicit_policy(plan, required):
    plan["conditional_context_required"] = required

    if not required:
        plan["conditional_payroll_context"] = None

    assert validate_server_conditional_plan(plan) == plan


# Reject missing mandatory context.
@pytest.mark.parametrize("context", [None, {}, [], "context", False])
def test_required_context_cannot_be_omitted(plan, context):
    plan["conditional_payroll_context"] = context

    with pytest.raises(BackendTrustError):
        validate_server_conditional_plan(plan)


# Reject unauthorized context injection.
@pytest.mark.parametrize("context", [{}, {"case_id": "CASE-001"}, [], False])
def test_nonconditional_policy_rejects_context(plan, context):
    plan["conditional_context_required"] = False
    plan["conditional_payroll_context"] = context

    with pytest.raises(BackendTrustError):
        validate_server_conditional_plan(plan)


# Reject non-boolean routing decisions.
@pytest.mark.parametrize("required", [None, 0, 1, "true", "false"])
def test_invalid_routing_policy(plan, required):
    plan["conditional_context_required"] = required

    with pytest.raises(BackendTrustError):
        validate_server_conditional_plan(plan)


# Reject missing mandatory plan fields.
@pytest.mark.parametrize("field", [
    "expected_ds3_document_ids",
    "expected_ds5_request_ids",
    "correlation_manifest",
    "conditional_context_required",
    "conditional_payroll_context",
])
def test_missing_plan_field(plan, field):
    del plan[field]

    with pytest.raises(BackendTrustError):
        validate_server_conditional_plan(plan)


# Reject unexpected trust indicators and other fields.
@pytest.mark.parametrize("field", [
    "actor_authenticated",
    "conditional_provider",
    "conditional_authorization",
])
def test_unexpected_plan_field(plan, field):
    plan[field] = True

    with pytest.raises(BackendTrustError):
        validate_server_conditional_plan(plan)


# Reject malformed plan containers.
@pytest.mark.parametrize("value", [None, [], "plan", True])
def test_invalid_plan_container(value):
    with pytest.raises(BackendTrustError):
        validate_server_conditional_plan(value)


# Ensure deep-copy isolation.
def test_original_plan_is_preserved(plan):
    before = deepcopy(plan)
    result = validate_server_conditional_plan(plan)

    result["conditional_payroll_context"]["case_id"] = "ALTERED"
    result["expected_ds3_document_ids"].append("DOC-002")
    result["correlation_manifest"]["case_id"] = "ALTERED"

    assert plan == before
