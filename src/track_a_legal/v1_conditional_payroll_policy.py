"""Independent routing policy for conditional payroll execution."""

from copy import deepcopy
from typing import Any, Protocol

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


class ConditionalPayrollPolicyError(ValueError):
    """Reject unauthorized conditional execution routing."""


class ConditionalPayrollPolicyProvider(Protocol):
    """Application-configured provider of execution policy."""

    def __call__(
        self,
        *,
        case_id: str,
        request_id: str,
    ) -> dict[str, Any]:
        ...


def _require(condition, message):
    """Fail closed on invalid routing policy."""

    if not condition:
        raise ConditionalPayrollPolicyError(message)


def resolve_conditional_execution_policy(
    *,
    request,
    conditional_context,
    policy_provider,
):
    """Determine whether conditional execution is required."""

    request = deepcopy(request)
    context = deepcopy(conditional_context)

    _require(
        isinstance(request, dict),
        "Invalid conditional policy request.",
    )

    case_id = request.get("case_id")
    request_id = request.get("request_id")

    for identifier in (case_id, request_id):
        _require(
            isinstance(identifier, str) and identifier.strip(),
            "Invalid conditional policy scope.",
        )

    # Never infer routing from caller-provided context alone.
    _require(
        callable(policy_provider),
        "Independent conditional policy provider required.",
    )

    try:
        decision = policy_provider(
            case_id=case_id,
            request_id=request_id,
        )
    except Exception as exc:
        raise ConditionalPayrollPolicyError(
            "Conditional execution policy unavailable."
        ) from exc

    decision = deepcopy(decision)

    expected_keys = {
        "policy_version",
        "case_id",
        "request_id",
        "actor_authenticated",
        "actor_authorized",
        "policy_current",
        "conditional_context_required",
        "expected_request_sha256",
    }

    _require(
        isinstance(decision, dict)
        and set(decision) == expected_keys,
        "Invalid conditional execution policy contract.",
    )

    _require(
        decision["policy_version"]
        == "ds4_conditional_execution_policy.v1",
        "Unsupported conditional execution policy.",
    )

    _require(
        decision["case_id"] == case_id
        and decision["request_id"] == request_id,
        "Conditional execution policy scope mismatch.",
    )

    for field in (
        "actor_authenticated",
        "actor_authorized",
        "policy_current",
    ):
        _require(
            decision[field] is True,
            f"Conditional execution policy rejected: {field}.",
        )

    _require(
        decision["expected_request_sha256"]
        == canonical_fingerprint(request),
        "Conditional policy request integrity mismatch.",
    )

    required = decision["conditional_context_required"]

    _require(
        type(required) is bool,
        "Invalid conditional routing requirement.",
    )

    # Reject both omission and unauthorized injection.
    if required:
        _require(
            isinstance(context, dict) and bool(context),
            "Mandatory conditional payroll context missing.",
        )
    else:
        _require(
            context is None,
            "Unexpected conditional payroll context.",
        )

    return {
        "resolution_version":
            "ds4_conditional_execution_policy_resolution.v1",
        "case_id": case_id,
        "request_id": request_id,
        "policy_origin": "configured_backend_provider",
        "backend_trust_checks_passed": True,
        "conditional_context_required": required,
        "routing_consistency_validated": True,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
