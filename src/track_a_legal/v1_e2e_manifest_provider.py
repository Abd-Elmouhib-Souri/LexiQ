"""Trusted manifest retrieval boundary for the DS4 E2E pipeline."""

from copy import deepcopy
from typing import Any, Protocol

from src.track_a_legal.v1_ds3_legal_context import (
    _require_identifier,
)
from src.track_a_legal.v1_e2e_coverage import (
    validate_e2e_coverage,
)


class ManifestTrustError(ValueError):
    """Reject missing or untrusted E2E coverage references."""


class CoverageManifestProvider(Protocol):
    """Backend interface for independently stored coverage manifests.

    The implementation must authenticate the current actor,
    authorize access to the case and request, and retrieve an
    authoritative coverage manifest.

    The provider must never be resolved from caller payloads
    or LLM-generated instructions.
    """

    def __call__(
        self,
        *,
        case_id: str,
        request_id: str,
    ) -> dict[str, Any]:
        ...


def resolve_e2e_coverage(
    *,
    request: dict[str, Any],
    ds3_documents: list[dict[str, Any]],
    ds5_exchanges: list[dict[str, Any]],
    manifest_provider: CoverageManifestProvider | None = None,
) -> dict[str, Any]:
    """Retrieve independent coverage before validating supplied sources."""

    # Fail closed when no trusted provider is configured.
    if manifest_provider is None or not callable(
        manifest_provider
    ):
        raise ManifestTrustError(
            "Trusted coverage manifest provider required."
        )

    if not isinstance(request, dict):
        raise ManifestTrustError("Invalid DS4 request.")

    if not isinstance(ds3_documents, list):
        raise ManifestTrustError("Invalid E2E DS3 collection.")

    if not isinstance(ds5_exchanges, list):
        raise ManifestTrustError("Invalid E2E DS5 collection.")

    # Snapshot the inputs before invoking external code.
    request = deepcopy(request)
    documents = deepcopy(ds3_documents)
    exchanges = deepcopy(ds5_exchanges)

    case_id = _require_identifier(
        request.get("case_id"), "case_id"
    )

    request_id = _require_identifier(
        request.get("request_id"), "request_id"
    )

    # Retrieve the reference independently of supplied sources.
    # Never forward documents, facts or salary exchanges.
    try:
        decision = manifest_provider(
            case_id=case_id,
            request_id=request_id,
        )
    except Exception as exc:
        raise ManifestTrustError(
            "Trusted coverage manifest retrieval failed."
        ) from exc

    if not isinstance(decision, dict):
        raise ManifestTrustError(
            "Invalid coverage manifest provider response."
        )

    decision = deepcopy(decision)

    # Require an explicit internal backend contract.
    required_fields = {
        "provider_response_version",
        "case_id",
        "request_id",
        "actor_authenticated",
        "actor_authorized",
        "manifest_current",
        "manifest",
    }

    if set(decision) != required_fields:
        raise ManifestTrustError(
            "Invalid coverage manifest provider contract."
        )

    if decision["provider_response_version"] != (
        "ds4_e2e_manifest_provider.v1"
    ):
        raise ManifestTrustError(
            "Unsupported coverage manifest provider version."
        )

    # Never accept integers or truthy strings as authorization.
    for field in (
        "actor_authenticated",
        "actor_authorized",
        "manifest_current",
    ):

        if decision[field] is not True:
            raise ManifestTrustError(
                f"Coverage manifest trust check failed: {field}."
            )

    # Prevent cross-case and cross-request manifest reuse.
    if decision["case_id"] != case_id:
        raise ManifestTrustError(
            "Coverage provider case_id mismatch."
        )

    if decision["request_id"] != request_id:
        raise ManifestTrustError(
            "Coverage provider request_id mismatch."
        )

    manifest = decision["manifest"]

    if not isinstance(manifest, dict):
        raise ManifestTrustError(
            "Invalid trusted coverage manifest."
        )

    # Reuse the qualified coverage validator.
    coverage = validate_e2e_coverage(
        request=request,
        expected_manifest=manifest,
        ds3_documents=documents,
        ds5_exchanges=exchanges,
    )

    # Distinguish backend assertions from cryptographic proof.
    return {
        "resolution_version": "ds4_e2e_coverage_resolution.v1",
        "case_id": case_id,
        "request_id": request_id,
        "manifest_origin": "configured_backend_provider",
        "backend_trust_checks_passed": True,
        "coverage_validated": True,
        "coverage": deepcopy(coverage),
        "expected_manifest": deepcopy(manifest),
        "manifest_authenticity_verified": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
