"""Independent authorization boundary for DS2 legal retrieval."""

import json
import re

from copy import deepcopy
from datetime import date
from hmac import compare_digest
from pathlib import Path
from typing import Any, Protocol

from jsonschema import Draft202012Validator, FormatChecker

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)

from src.track_a_legal.v1_ds3_legal_context import (
    _require_identifier,
)


SCHEMA_ROOT = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "mock_cards"
    / "schemas"
)


def _load_validator(filename):
    """Load an official contract with strict format validation."""

    schema = json.loads(
        (SCHEMA_ROOT / filename).read_text(
            encoding="utf-8-sig"
        )
    )

    return Draft202012Validator(
        schema,
        format_checker=FormatChecker(),
    )


_DS2_VALIDATOR = _load_validator(
    "legal_retrieval_search_request.v0.schema.json"
)

_DS4_VALIDATOR = _load_validator(
    "track_a_request.v1.schema.json"
)


class DS2AuthorizationError(ValueError):
    """Reject unauthorized or inconsistent legal retrieval."""


class DS2AuthorizationProvider(Protocol):
    """Application-configured independent retrieval authorization."""

    def __call__(
        self,
        *,
        case_id: str,
        request_id: str,
        ds2_request_id: str,
    ) -> dict[str, Any]:
        ...


def _validate_reference_date(value):
    """Preserve explicit reference dates without guessing."""

    if value is None:
        return None

    if not isinstance(value, str):
        raise DS2AuthorizationError(
            "Invalid legal reference date."
        )

    try:
        parsed = date.fromisoformat(value)

    except ValueError as exc:
        raise DS2AuthorizationError(
            "Invalid legal reference date."
        ) from exc

    if parsed.isoformat() != value:
        raise DS2AuthorizationError(
            "Invalid legal reference date format."
        )

    return value


def _verify_digest(actual, expected, label):
    """Verify an independently stored SHA-256 fingerprint."""

    if (
        not isinstance(expected, str)
        or re.fullmatch(r"[0-9a-f]{64}", expected) is None
    ):
        raise DS2AuthorizationError(
            f"Invalid {label} fingerprint."
        )

    if not compare_digest(actual, expected):
        raise DS2AuthorizationError(
            f"{label} fingerprint mismatch."
        )


def authorize_ds2_retrieval(
    *,
    ds4_request: dict[str, Any],
    ds2_request: dict[str, Any],
    authorization_provider: DS2AuthorizationProvider | None = None,
) -> dict[str, Any]:
    """Authorize the complete retrieval request before execution.

    The configured provider must retrieve authorization references
    independently of the supplied request contents.

    Authorization does not prove legal applicability or authenticity.
    """

    if not callable(authorization_provider):
        raise DS2AuthorizationError(
            "Trusted DS2 authorization provider required."
        )

    if not isinstance(ds4_request, dict):
        raise DS2AuthorizationError(
            "Invalid DS4 authorization request."
        )

    if not isinstance(ds2_request, dict):
        raise DS2AuthorizationError(
            "Invalid DS2 authorization request."
        )

    # Preserve immutable logical snapshots.
    request = deepcopy(ds4_request)
    retrieval = deepcopy(ds2_request)

    request_fingerprint = canonical_fingerprint(request)
    retrieval_fingerprint = canonical_fingerprint(retrieval)

    # Validate both official contracts before backend access.
    if not _DS4_VALIDATOR.is_valid(request):
        raise DS2AuthorizationError(
            "Invalid DS4 authorization contract."
        )

    if not _DS2_VALIDATOR.is_valid(retrieval):
        raise DS2AuthorizationError(
            "Invalid DS2 authorization contract."
        )

    case_id = _require_identifier(
        request.get("case_id"),
        "case_id",
    )

    request_id = _require_identifier(
        request.get("request_id"),
        "request_id",
    )

    ds2_request_id = _require_identifier(
        retrieval.get("request_id"),
        "DS2 request_id",
    )

    _require_identifier(
        retrieval.get("query"),
        "DS2 query",
    )

    # Reject previously supplied uncontrolled legal sources.
    if request.get("legal_sources"):
        raise DS2AuthorizationError(
            "Preexisting legal sources are not authorized."
        )

    # Preserve explicit temporal consistency before retrieval.
    ds4_date = _validate_reference_date(
        request.get("reference_date")
    )

    ds2_date = _validate_reference_date(
        retrieval.get("reference_date")
    )

    if ds4_date != ds2_date:
        raise DS2AuthorizationError(
            "DS2 and DS4 reference dates differ."
        )

    # Request independently stored authorization metadata.
    # Never send the query or source content to construct approval.
    try:

        decision = authorization_provider(
            case_id=case_id,
            request_id=request_id,
            ds2_request_id=ds2_request_id,
        )

    except Exception as exc:

        raise DS2AuthorizationError(
            "Trusted DS2 authorization retrieval failed."
        ) from exc

    if not isinstance(decision, dict):
        raise DS2AuthorizationError(
            "Invalid DS2 authorization response."
        )

    decision = deepcopy(decision)

    expected_fields = {
        "authorization_version",
        "case_id",
        "request_id",
        "ds2_request_id",
        "actor_authenticated",
        "actor_authorized",
        "authorization_current",
        "retrieval_scope_authorized",
        "expected_ds4_request_sha256",
        "expected_ds2_request_sha256",
    }

    if set(decision) != expected_fields:
        raise DS2AuthorizationError(
            "Invalid DS2 authorization provider contract."
        )

    if decision["authorization_version"] != (
        "ds4_ds2_retrieval_authorization.v1"
    ):
        raise DS2AuthorizationError(
            "Unsupported DS2 authorization version."
        )

    # Require exact boolean authorization indicators.
    for field in (
        "actor_authenticated",
        "actor_authorized",
        "authorization_current",
        "retrieval_scope_authorized",
    ):

        if decision[field] is not True:
            raise DS2AuthorizationError(
                f"DS2 authorization trust check failed: {field}."
            )

    # Reject cross-case and cross-request authorization reuse.
    for field, expected in (
        ("case_id", case_id),
        ("request_id", request_id),
        ("ds2_request_id", ds2_request_id),
    ):

        if decision[field] != expected:
            raise DS2AuthorizationError(
                f"DS2 authorization scope mismatch: {field}."
            )

    # Verify the complete DS4 and DS2 request snapshots.
    _verify_digest(
        request_fingerprint,
        decision["expected_ds4_request_sha256"],
        "DS4 authorization",
    )

    _verify_digest(
        retrieval_fingerprint,
        decision["expected_ds2_request_sha256"],
        "DS2 authorization",
    )

    # Detect any unexpected internal mutation.
    if canonical_fingerprint(request) != request_fingerprint:
        raise DS2AuthorizationError(
            "DS4 request mutation during authorization."
        )

    if canonical_fingerprint(retrieval) != retrieval_fingerprint:
        raise DS2AuthorizationError(
            "DS2 request mutation during authorization."
        )

    return {
        "resolution_version": (
            "ds4_ds2_authorization_resolution.v1"
        ),
        "case_id": case_id,
        "request_id": request_id,
        "ds2_request_id": ds2_request_id,
        "authorization_origin": (
            "configured_backend_provider"
        ),
        "backend_trust_checks_passed": True,
        "retrieval_scope_authorized": True,
        "independent_reference_matched": True,
        "request_contracts_validated": True,
        "reference_dates_consistent": True,
        "explicit_reference_date_available": (
            ds4_date is not None
        ),
        "ds4_request_sha256": request_fingerprint,
        "ds2_request_sha256": retrieval_fingerprint,
        "retrieval_execution_performed": False,
        "legal_applicability_verified": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
