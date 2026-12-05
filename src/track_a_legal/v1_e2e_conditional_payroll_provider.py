"""Independent backend trust boundary for conditional payroll."""

import re

from copy import deepcopy
from hmac import compare_digest
from typing import Any, Protocol

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)
from src.track_a_legal.v1_e2e_conditional_payroll import (
    validate_e2e_conditional_payroll,
)


class ConditionalPayrollTrustError(ValueError):
    """Reject missing or inconsistent backend trust references."""


class ConditionalPayrollProvider(Protocol):
    """Application-configured independent conditional context provider."""

    def __call__(
        self,
        *,
        case_id: str,
        request_id: str,
    ) -> dict[str, Any]:
        ...


def _require(condition, message):
    """Fail closed when a trust requirement is not satisfied."""
    if not condition:
        raise ConditionalPayrollTrustError(message)


def _verify_digest(actual, expected, label):
    """Compare exact canonical SHA-256 fingerprints."""
    for value in (actual, expected):
        _require(
            isinstance(value, str)
            and re.fullmatch(r"[0-9a-f]{64}", value) is not None,
            f"Invalid {label} fingerprint.",
        )

    _require(
        compare_digest(actual, expected),
        f"{label} fingerprint mismatch.",
    )


def resolve_conditional_payroll(
    *,
    request,
    ds3_documents,
    ds5_exchanges,
    conditional_context,
    salary_resolution,
    conditional_provider=None,
):
    """Resolve conditional references without certifying legal facts."""

    # Require an independently configured provider.
    _require(
        callable(conditional_provider),
        "Trusted conditional payroll provider required.",
    )

    # Isolate original inputs before invoking external components.
    request = deepcopy(request)
    documents = deepcopy(ds3_documents)
    exchanges = deepcopy(ds5_exchanges)
    context = deepcopy(conditional_context)
    salary_resolution = deepcopy(salary_resolution)

    # Reuse documentary and salary correlation validation.
    validated = validate_e2e_conditional_payroll(
        request=request,
        ds3_documents=documents,
        ds5_exchanges=exchanges,
        conditional_context=context,
        salary_resolution=salary_resolution,
    )

    case_id = validated["case_id"]
    request_id = validated["request_id"]

    # Retrieve independent references using scope identifiers only.
    try:
        decision = conditional_provider(
            case_id=case_id,
            request_id=request_id,
        )
    except Exception as exc:
        raise ConditionalPayrollTrustError(
            "Trusted conditional payroll retrieval failed."
        ) from exc

    _require(
        isinstance(decision, dict),
        "Invalid conditional payroll provider response.",
    )

    decision = deepcopy(decision)

    # Require an exact versioned internal provider contract.
    expected_keys = {
        "provider_response_version",
        "case_id",
        "request_id",
        "actor_authenticated",
        "actor_authorized",
        "context_current",
        "expected_context_sha256",
        "expected_salary_correlation_sha256",
        "expected_request_sha256",
    }

    _require(
        set(decision) == expected_keys,
        "Invalid conditional payroll provider contract.",
    )

    _require(
        decision["provider_response_version"]
        == "ds4_conditional_payroll_provider.v1",
        "Unsupported conditional payroll provider version.",
    )

    # Require exact trust indicators, not truthy values.
    for field in (
        "actor_authenticated",
        "actor_authorized",
        "context_current",
    ):
        _require(
            decision[field] is True,
            f"Conditional payroll trust check failed: {field}.",
        )

    # Prevent reuse across cases or requests.
    _require(
        decision["case_id"] == case_id
        and decision["request_id"] == request_id,
        "Conditional payroll provider scope mismatch.",
    )

    # Bind the context, salary correlation and original DS4 request.
    _verify_digest(
        validated["conditional_context_sha256"],
        decision["expected_context_sha256"],
        "Conditional context",
    )

    _verify_digest(
        validated["salary_correlation_sha256"],
        decision["expected_salary_correlation_sha256"],
        "Salary correlation",
    )

    _verify_digest(
        canonical_fingerprint(request),
        decision["expected_request_sha256"],
        "DS4 request",
    )

    # Preserve the distinction between integrity and authenticity.
    return {
        "resolution_version": (
            "ds4_conditional_payroll_resolution.v1"
        ),
        "case_id": case_id,
        "request_id": request_id,
        "context_origin": "configured_backend_provider",
        "backend_trust_checks_passed": True,
        "independent_reference_matched": True,
        "conditional_context_sha256": (
            validated["conditional_context_sha256"]
        ),
        "salary_correlation_sha256": (
            validated["salary_correlation_sha256"]
        ),
        "validation": deepcopy(validated),
        "conditional_context_authenticated": False,
        "documentary_provenance_verified": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "salary_debt": None,
        "legal_conclusion": None,
    }
