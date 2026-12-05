"""Strict coverage validation for the DS4 end-to-end pipeline."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds3_legal_context import (
    _require_identifier,
)


def _unique_identifiers(
    values: Any,
    label: str,
) -> set[str]:
    """Validate an explicit collection of unique identifiers."""

    if not isinstance(values, list):
        raise ValueError(f"Invalid {label} collection.")

    identifiers = [
        _require_identifier(value, label)
        for value in values
    ]

    if len(identifiers) != len(set(identifiers)):
        raise ValueError(f"Duplicate {label}.")

    return set(identifiers)


def validate_e2e_coverage(
    *,
    request: dict[str, Any],
    expected_manifest: dict[str, Any],
    ds3_documents: list[dict[str, Any]],
    ds5_exchanges: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compare supplied sources against an independent expected manifest.

    The application must obtain the manifest from an authorized
    backend independently of the supplied documentary payloads.

    This function validates coverage, not manifest authenticity.
    """

    if not isinstance(request, dict):
        raise ValueError("Invalid DS4 request.")

    if not isinstance(expected_manifest, dict):
        raise ValueError("Expected E2E coverage manifest required.")

    if not isinstance(ds3_documents, list):
        raise ValueError("Invalid E2E DS3 collection.")

    if not isinstance(ds5_exchanges, list):
        raise ValueError("Invalid E2E DS5 collection.")

    request = deepcopy(request)
    manifest = deepcopy(expected_manifest)
    documents = deepcopy(ds3_documents)
    exchanges = deepcopy(ds5_exchanges)

    case_id = _require_identifier(
        request.get("case_id"), "case_id"
    )

    request_id = _require_identifier(
        request.get("request_id"), "request_id"
    )

    required_fields = {
        "manifest_version",
        "case_id",
        "request_id",
        "expected_ds3_document_ids",
        "expected_ds5_request_ids",
    }

    # Reject undocumented fields and unsupported manifest versions.
    if set(manifest) != required_fields:
        raise ValueError("Invalid E2E coverage manifest structure.")

    if manifest["manifest_version"] != "ds4_e2e_coverage.v1":
        raise ValueError("Unsupported E2E coverage manifest version.")

    if manifest["case_id"] != case_id:
        raise ValueError("E2E manifest case_id mismatch.")

    if manifest["request_id"] != request_id:
        raise ValueError("E2E manifest request_id mismatch.")

    expected_documents = _unique_identifiers(
        manifest["expected_ds3_document_ids"],
        "expected DS3 document identifier",
    )

    expected_exchanges = _unique_identifiers(
        manifest["expected_ds5_request_ids"],
        "expected DS5 request identifier",
    )

    supplied_documents = []

    # Extract actual documentary identities.
    for document in documents:

        if not isinstance(document, dict):
            raise ValueError("Invalid E2E DS3 document.")

        response = document.get("response")

        if not isinstance(response, dict):
            raise ValueError("Invalid E2E DS3 response.")

        if response.get("case_id") != case_id:
            raise ValueError("E2E DS3 case_id mismatch.")

        supplied_documents.append(
            _require_identifier(
                response.get("document_id"),
                "DS3 document_id",
            )
        )

    actual_documents = _unique_identifiers(
        supplied_documents,
        "supplied DS3 document identifier",
    )

    supplied_exchanges = []

    # Extract actual salary exchange identities.
    for exchange in exchanges:

        if not isinstance(exchange, dict):
            raise ValueError("Invalid E2E DS5 exchange.")

        if set(exchange) != {
            "case_id",
            "request",
            "response",
        }:
            raise ValueError("Invalid E2E DS5 exchange structure.")

        if exchange["case_id"] != case_id:
            raise ValueError("E2E DS5 case_id mismatch.")

        salary_request = exchange["request"]
        salary_response = exchange["response"]

        if not isinstance(salary_request, dict):
            raise ValueError("Invalid E2E DS5 request.")

        if not isinstance(salary_response, dict):
            raise ValueError("Invalid E2E DS5 response.")

        salary_request_id = _require_identifier(
            salary_request.get("request_id"),
            "DS5 request_id",
        )

        if salary_response.get("request_id") != salary_request_id:
            raise ValueError("E2E DS5 response request_id mismatch.")

        supplied_exchanges.append(salary_request_id)

    actual_exchanges = _unique_identifiers(
        supplied_exchanges,
        "supplied DS5 request identifier",
    )

    # Require exact coverage: neither omission nor unexpected addition.
    if expected_documents - actual_documents:
        raise ValueError("Missing expected DS3 documents.")

    if actual_documents - expected_documents:
        raise ValueError("Unexpected DS3 documents.")

    if expected_exchanges - actual_exchanges:
        raise ValueError("Missing expected DS5 exchanges.")

    if actual_exchanges - expected_exchanges:
        raise ValueError("Unexpected DS5 exchanges.")

    # Do not claim that the manifest itself is authenticated.
    return {
        "coverage_version": "ds4_e2e_coverage_result.v1",
        "case_id": case_id,
        "request_id": request_id,
        "coverage_validated": True,
        "manifest_authenticity_verified": False,
        "ds3_document_count": len(actual_documents),
        "ds5_exchange_count": len(actual_exchanges),
        "ds3_document_ids": sorted(actual_documents),
        "ds5_request_ids": sorted(actual_exchanges),
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
