"""Strict DS2 retrieval preparation for the DS4 E2E pipeline."""

import json

from copy import deepcopy
from pathlib import Path
from typing import Any, Protocol

from jsonschema import Draft202012Validator, FormatChecker

from src.track_a_legal.v1_case_analysis import SCHEMA

from src.track_a_legal.v1_e2e_ds2_semantic_validation import (
    validate_ds2_semantics,
)
from src.track_a_legal.v1_ds2_adapter import (
    validate_ds2_response,
)
from src.track_a_legal.tools.ds2_v1_legal_sources import (
    map_ds2_to_v1_legal_sources,
)
from src.track_a_legal.v1_ds3_legal_context import (
    _require_identifier,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


_SCHEMA_ROOT = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "mock_cards"
    / "schemas"
)


def _load_validator(filename: str):
    """Load an official shared contract with format validation."""

    with (_SCHEMA_ROOT / filename).open(
        encoding="utf-8"
    ) as schema_file:

        schema = json.load(schema_file)

    Draft202012Validator.check_schema(schema)

    return Draft202012Validator(
        schema,
        format_checker=FormatChecker(),
    )


_REQUEST_VALIDATOR = _load_validator(
    "legal_retrieval_search_request.v0.schema.json"
)

_RESPONSE_VALIDATOR = _load_validator(
    "legal_retrieval_search_response.v0.schema.json"
)

_DS4_VALIDATOR = Draft202012Validator(
    SCHEMA,
    format_checker=FormatChecker(),
)


class DS2RetrievalError(ValueError):
    """Reject invalid or unavailable legal retrieval results."""


class DS2RetrievalProvider(Protocol):
    """Application-configured DS2 retrieval interface."""

    def __call__(
        self,
        request: dict[str, Any],
        *,
        live: bool,
    ) -> dict[str, Any]:
        ...


def prepare_e2e_ds2_sources(
    *,
    ds4_request: dict[str, Any],
    ds2_request: dict[str, Any],
    retrieval_provider: DS2RetrievalProvider | None = None,
) -> dict[str, Any]:
    """Prepare legal sources using a strictly validated DS2 exchange.

    The provider must be configured by trusted application code.
    A response declaring LIVE mode is not proof of real execution
    or official legal authenticity.
    """

    if not callable(retrieval_provider):
        raise DS2RetrievalError(
            "Configured DS2 retrieval provider required."
        )

    if not isinstance(ds4_request, dict):
        raise DS2RetrievalError("Invalid DS4 request.")

    if not isinstance(ds2_request, dict):
        raise DS2RetrievalError("Invalid DS2 request.")

    # Preserve the original requests.
    prepared_request = deepcopy(ds4_request)
    retrieval_request = deepcopy(ds2_request)

    case_id = _require_identifier(
        prepared_request.get("case_id"),
        "DS4 case_id",
    )

    ds4_request_id = _require_identifier(
        prepared_request.get("request_id"),
        "DS4 request_id",
    )

    ds2_request_id = _require_identifier(
        retrieval_request.get("request_id"),
        "DS2 request_id",
    )

    # Do not combine retrieved sources with uncontrolled sources.
    if prepared_request.get("legal_sources"):
        raise DS2RetrievalError(
            "DS4 request already contains legal sources."
        )

    # Validate both request contracts before invoking DS2.
    if not _DS4_VALIDATOR.is_valid(prepared_request):
        raise DS2RetrievalError(
            "Invalid DS4 request contract."
        )

    if not _REQUEST_VALIDATOR.is_valid(retrieval_request):
        raise DS2RetrievalError(
            "Invalid DS2 request contract."
        )

    original_request_fingerprint = canonical_fingerprint(
        retrieval_request
    )

    # Explicitly require LIVE mode without automatic fallback.
    try:

        response = retrieval_provider(
            deepcopy(retrieval_request),
            live=True,
        )

    except Exception as exc:

        raise DS2RetrievalError(
            "DS2 retrieval execution failed."
        ) from exc

    if not isinstance(response, dict):
        raise DS2RetrievalError(
            "Invalid DS2 retrieval response."
        )

    response = deepcopy(response)

    # Validate the complete official response contract.
    if not _RESPONSE_VALIDATOR.is_valid(response):
        raise DS2RetrievalError(
            "Invalid DS2 response contract."
        )

    if response.get("request_id") != ds2_request_id:
        raise DS2RetrievalError(
            "DS2 response request_id mismatch."
        )

    if response.get("mode") != "live":
        raise DS2RetrievalError(
            "Non-LIVE DS2 response rejected."
        )

    if response.get("status") != "ok":
        raise DS2RetrievalError(
            "DS2 retrieval did not succeed."
        )

    # Preserve the historical DS2 validation policy.
    if not validate_ds2_response(response):
        raise DS2RetrievalError(
            "DS2 response failed existing validation."
        )

    # Validate cross-field and temporal consistency before mapping.
    semantic_validation = validate_ds2_semantics(
        ds4_request=prepared_request,
        ds2_request=retrieval_request,
        ds2_response=response,
    )

    if semantic_validation.get(
        "semantic_constraints_validated"
    ) is not True:
        raise DS2RetrievalError(
            "DS2 semantic validation failed."
        )

    # Reuse the existing official DS2-to-DS4 mapper.
    legal_sources = map_ds2_to_v1_legal_sources(
        deepcopy(response)
    )

    if not isinstance(legal_sources, list):
        raise DS2RetrievalError(
            "Invalid mapped DS2 legal sources."
        )

    # Require exact preservation of all returned article versions.
    if len(legal_sources) != semantic_validation["article_count"]:
        raise DS2RetrievalError(
            "DS2 mapped article coverage mismatch."
        )

    # Preserve exact article identities and ordering.
    expected_article_ids = [
        article["article_id"]
        for article in response["results"]
    ]

    mapped_article_ids = [
        item.get("article_id")
        for item in legal_sources
    ]

    if mapped_article_ids != expected_article_ids:
        raise DS2RetrievalError(
            "DS2 mapped article identity mismatch."
        )

    # Never fabricate a source to complete the analysis.
    prepared_request["legal_sources"] = deepcopy(
        legal_sources
    )

    if not _DS4_VALIDATOR.is_valid(prepared_request):
        raise DS2RetrievalError(
            "Invalid enriched DS4 request contract."
        )

    if canonical_fingerprint(
        retrieval_request
    ) != original_request_fingerprint:

        raise DS2RetrievalError(
            "DS2 retrieval request mutation detected."
        )

    # Internal preparation result, not an official Track A response.
    return {
        "preparation_version": "ds4_e2e_ds2_preparation.v1",
        "case_id": case_id,
        "request_id": ds4_request_id,
        "ds2_request_id": ds2_request_id,
        "retrieval_mode_requested": "live",
        "retrieval_mode_reported": response["mode"],
        "retrieval_status": response["status"],
        "source_count": len(legal_sources),
        "semantic_validation": deepcopy(semantic_validation),
        "sources_available": bool(legal_sources),
        "request_response_correlation_validated": True,
        "original_ds2_request": deepcopy(retrieval_request),
        "original_ds2_response": deepcopy(response),
        "prepared_request": deepcopy(prepared_request),
        "automatic_fallback_used": False,
        "real_live_execution_verified": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
