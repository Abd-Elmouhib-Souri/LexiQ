"""Trusted backend boundary for DS3/DS5 salary associations."""

import re

from copy import deepcopy
from hmac import compare_digest
from typing import Any, Protocol

from src.track_a_legal.v1_ds3_legal_context import (
    _require_identifier,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)

from src.track_a_legal.v1_e2e_salary_correlation import (
    validate_salary_correlation,
)


class SalaryCorrelationTrustError(ValueError):
    """Reject untrusted or inconsistent salary associations."""


class SalaryCorrelationProvider(Protocol):
    """Application-configured independent association provider."""

    def __call__(
        self,
        *,
        case_id: str,
        request_id: str,
    ) -> dict[str, Any]:
        ...


def _verify_digest(actual, expected, label):
    """Compare exact SHA-256 fingerprints."""

    for value in (actual, expected):

        if not isinstance(value, str):
            raise SalaryCorrelationTrustError(
                f"Invalid {label} fingerprint."
            )

        if re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise SalaryCorrelationTrustError(
                f"Invalid {label} fingerprint."
            )

    if not compare_digest(actual, expected):
        raise SalaryCorrelationTrustError(
            f"{label} fingerprint mismatch."
        )


def resolve_salary_correlation(
    *,
    request: dict[str, Any],
    ds3_documents: list[dict[str, Any]],
    ds5_exchanges: list[dict[str, Any]],
    correlation_provider: SalaryCorrelationProvider | None = None,
) -> dict[str, Any]:
    """Resolve associations from an independently configured backend.

    The provider must authenticate and authorize the actor,
    verify the current association record, and return fingerprints
    from independently stored references.

    Caller-provided associations cannot replace this provider.
    """

    if not callable(correlation_provider):
        raise SalaryCorrelationTrustError(
            "Trusted salary correlation provider required."
        )

    if not isinstance(request, dict):
        raise SalaryCorrelationTrustError(
            "Invalid salary correlation request."
        )

    if not isinstance(ds3_documents, list):
        raise SalaryCorrelationTrustError(
            "Invalid salary correlation documents."
        )

    if not isinstance(ds5_exchanges, list):
        raise SalaryCorrelationTrustError(
            "Invalid salary correlation exchanges."
        )

    # Preserve one source snapshot before the backend call.
    request = deepcopy(request)
    documents = deepcopy(ds3_documents)
    exchanges = deepcopy(ds5_exchanges)

    snapshot = {
        "request": request,
        "ds3_documents": documents,
        "ds5_exchanges": exchanges,
    }

    source_fingerprint = canonical_fingerprint(snapshot)

    case_id = _require_identifier(
        request.get("case_id"),
        "case_id",
    )

    request_id = _require_identifier(
        request.get("request_id"),
        "request_id",
    )

    # Retrieve independently stored association references.
    # Never send the source content to construct the reference.
    try:

        decision = correlation_provider(
            case_id=case_id,
            request_id=request_id,
        )

    except Exception as exc:

        raise SalaryCorrelationTrustError(
            "Trusted salary correlation retrieval failed."
        ) from exc

    if not isinstance(decision, dict):
        raise SalaryCorrelationTrustError(
            "Invalid salary correlation provider response."
        )

    decision = deepcopy(decision)

    expected_keys = {
        "provider_response_version",
        "case_id",
        "request_id",
        "actor_authenticated",
        "actor_authorized",
        "associations_current",
        "correlation_manifest",
        "expected_correlation_sha256",
    }

    if set(decision) != expected_keys:
        raise SalaryCorrelationTrustError(
            "Invalid salary correlation provider contract."
        )

    if decision["provider_response_version"] != (
        "ds4_salary_correlation_provider.v1"
    ):
        raise SalaryCorrelationTrustError(
            "Unsupported salary correlation provider version."
        )

    # Require exact boolean trust indicators.
    for field in (
        "actor_authenticated",
        "actor_authorized",
        "associations_current",
    ):

        if decision[field] is not True:
            raise SalaryCorrelationTrustError(
                f"Salary correlation trust check failed: {field}."
            )

    # Reject cross-case or cross-request association reuse.
    if decision["case_id"] != case_id:
        raise SalaryCorrelationTrustError(
            "Salary correlation provider case_id mismatch."
        )

    if decision["request_id"] != request_id:
        raise SalaryCorrelationTrustError(
            "Salary correlation provider request_id mismatch."
        )

    manifest = decision["correlation_manifest"]

    if not isinstance(manifest, dict):
        raise SalaryCorrelationTrustError(
            "Invalid trusted salary correlation manifest."
        )

    # Validate the actual supplied sources against the manifest.
    correlation = validate_salary_correlation(
        request=request,
        ds3_documents=documents,
        ds5_exchanges=exchanges,
        correlation_manifest=manifest,
    )

    if correlation.get(
        "correlation_consistency_validated"
    ) is not True:
        raise SalaryCorrelationTrustError(
            "Salary correlation consistency validation failed."
        )

    # Bind the complete normalized correlation result.
    # This includes every salary and linked document fingerprint.
    actual_fingerprint = canonical_fingerprint(
        correlation
    )

    _verify_digest(
        actual_fingerprint,
        decision["expected_correlation_sha256"],
        "Salary correlation",
    )

    if canonical_fingerprint(snapshot) != source_fingerprint:
        raise SalaryCorrelationTrustError(
            "Salary correlation source mutation detected."
        )

    # Preserve the distinction between backend trust and legal proof.
    return {
        "resolution_version": (
            "ds4_salary_correlation_resolution.v1"
        ),
        "case_id": case_id,
        "request_id": request_id,
        "correlation_origin": "configured_backend_provider",
        "backend_trust_checks_passed": True,
        "correlation_consistency_validated": True,
        "independent_reference_matched": True,
        "correlation_sha256": actual_fingerprint,
        "correlation": deepcopy(correlation),
        "salary_exchange_count": correlation[
            "salary_exchange_count"
        ],
        "document_linked_count": correlation[
            "document_linked_count"
        ],
        "independent_simulation_count": correlation[
            "independent_simulation_count"
        ],
        "association_authenticated": False,
        "temporal_business_consistency_verified": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "salary_debt": None,
        "legal_conclusion": None,
    }
