"""Trusted backend verification boundary for DS3 human review."""

import re
from copy import deepcopy
from hmac import compare_digest
from typing import Any, Protocol

from src.track_a_legal.v1_ds3_review_integrity import (
    build_review_integrity_binding,
    canonical_fingerprint,
)


class ReviewTrustError(ValueError):
    """Reject documentary reviews without trusted verification."""


class ReviewTrustVerifier(Protocol):
    """Interface implemented by an authorized backend service.

    The implementation must authenticate the actor, verify the
    server-side review session, enforce authorization and expiry,
    and prevent unauthorized replay.

    Never resolve this dependency from user input or an LLM.
    """

    def __call__(
        self,
        binding: dict[str, Any],
    ) -> dict[str, Any]:
        ...


def verify_review_trust(
    *,
    integrity_inputs: dict[str, Any],
    verifier: ReviewTrustVerifier | None = None,
) -> dict[str, Any]:
    """Require trusted verification before accepting human review."""

    # Fail closed when no trusted backend is configured.
    if verifier is None or not callable(verifier):
        raise ReviewTrustError(
            "Trusted review verifier required."
        )

    if not isinstance(integrity_inputs, dict):
        raise ReviewTrustError(
            "Invalid review integrity inputs."
        )

    # Independently reconstruct the complete integrity binding.
    try:
        binding = build_review_integrity_binding(
            **deepcopy(integrity_inputs)
        )
    except (TypeError, ValueError) as exc:
        raise ReviewTrustError(
            "Invalid documentary integrity binding."
        ) from exc

    expected_digest = binding["binding_sha256"]

    # Send an isolated copy to the configured backend.
    try:
        decision = verifier(deepcopy(binding))
    except Exception as exc:
        raise ReviewTrustError(
            "Trusted review verification failed."
        ) from exc

    if not isinstance(decision, dict):
        raise ReviewTrustError(
            "Invalid trusted verification response."
        )

    decision = deepcopy(decision)

    # Accept only the explicit internal verification contract.
    required_fields = {
        "verification_version",
        "binding_sha256",
        "verified",
        "reviewer_authenticated",
        "reviewer_authorized",
        "session_valid",
        "replay_policy_satisfied",
        "case_id",
        "request_id",
        "review_id",
        "organization_id",
        "user_id",
        "role",
    }

    if set(decision) != required_fields:
        raise ReviewTrustError(
            "Invalid trusted verification contract."
        )

    if decision["verification_version"] != (
        "ds4_ds3_review_verification.v1"
    ):
        raise ReviewTrustError(
            "Unsupported review verification version."
        )

    # Require actual booleans, not integers or truthy strings.
    required_checks = (
        "verified",
        "reviewer_authenticated",
        "reviewer_authorized",
        "session_valid",
        "replay_policy_satisfied",
    )

    for field in required_checks:

        if decision[field] is not True:
            raise ReviewTrustError(
                f"Trusted review check failed: {field}."
            )

    # Validate the digest format and compare against reconstruction.
    digest = decision["binding_sha256"]

    if (
        not isinstance(digest, str)
        or re.fullmatch(r"[0-9a-f]{64}", digest) is None
    ):
        raise ReviewTrustError(
            "Invalid trusted binding fingerprint."
        )

    if not compare_digest(digest, expected_digest):
        raise ReviewTrustError(
            "Trusted review fingerprint mismatch."
        )

    # Prevent cross-case, cross-session and cross-actor reuse.
    scope_fields = (
        "case_id",
        "request_id",
        "review_id",
        "organization_id",
        "user_id",
        "role",
    )

    for field in scope_fields:

        if (
            not isinstance(decision[field], str)
            or decision[field] != binding[field]
        ):
            raise ReviewTrustError(
                f"Trusted review scope mismatch: {field}."
            )

    # Preserve the distinction between review and legal validation.
    return {
        "trust_context_version": "ds4_ds3_review_trust.v1",
        "binding": deepcopy(binding),
        "verification": deepcopy(decision),
        "verification_sha256": canonical_fingerprint(decision),
        "confirmation_origin": "trusted_backend_verifier",
        "reviewer_authenticated": True,
        "reviewer_authorized": True,
        "session_valid": True,
        "replay_policy_satisfied": True,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
