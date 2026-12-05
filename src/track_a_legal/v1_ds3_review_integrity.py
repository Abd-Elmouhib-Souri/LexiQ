"""Deterministic integrity binding for DS3 human review."""

import json
from hashlib import sha256
from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds3_legal_context import (
    _require_identifier,
    _index_unique,
)


def canonical_fingerprint(value: Any) -> str:
    """Hash canonical JSON without claiming source authentication."""

    try:
        payload = json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")

    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError(
            "Invalid integrity fingerprint payload."
        ) from exc

    return sha256(payload).hexdigest()


def build_review_integrity_binding(
    *,
    case_id: str,
    request_id: str,
    review_id: str,
    organization_id: str,
    user_id: str,
    role: str,
    document_id: str,
    subject_id: str,
    evidence_id: str,
    ds3_response: dict[str, Any],
    original_facts: list[dict[str, Any]],
    confirmed_fact_ids: list[str],
    confirm_document_link: bool,
) -> dict[str, Any]:
    """Bind documentary data to a declared review scope."""

    identifiers = {
        "case_id": case_id,
        "request_id": request_id,
        "review_id": review_id,
        "organization_id": organization_id,
        "user_id": user_id,
        "role": role,
        "document_id": document_id,
        "subject_id": subject_id,
        "evidence_id": evidence_id,
    }

    for name, value in identifiers.items():
        _require_identifier(value, name)

    if confirm_document_link is not True:
        raise ValueError(
            "Explicit document link confirmation required."
        )

    if not isinstance(ds3_response, dict):
        raise ValueError("Invalid DS3 response.")

    # Correlate the original response with the declared scope.
    if ds3_response.get("case_id") != case_id:
        raise ValueError("DS3 case_id mismatch.")

    if ds3_response.get("card_id") != case_id:
        raise ValueError("DS3 card_id mismatch.")

    if ds3_response.get("request_id") != request_id:
        raise ValueError("DS3 request_id mismatch.")

    if ds3_response.get("document_id") != document_id:
        raise ValueError("DS3 document_id mismatch.")

    originals = _index_unique(
        original_facts,
        "fact_id",
        "original documentary fact",
    )

    if not originals:
        raise ValueError("Missing original documentary facts.")

    # Bind every fact to the same documentary scope.
    for fact in originals.values():

        if fact.get("document_id") != document_id:
            raise ValueError("Original fact document_id mismatch.")

        if fact.get("subject_id") != subject_id:
            raise ValueError("Original fact subject_id mismatch.")

        if fact.get("evidence_id") != evidence_id:
            raise ValueError("Original fact evidence_id mismatch.")

        if fact.get("user_confirmed") is not False:
            raise ValueError("Unexpected original confirmation.")

    if (
        not isinstance(confirmed_fact_ids, list)
        or not confirmed_fact_ids
    ):
        raise ValueError("Invalid confirmed fact selection.")

    selection = [
        _require_identifier(item, "confirmed fact_id")
        for item in confirmed_fact_ids
    ]

    if len(selection) != len(set(selection)):
        raise ValueError("Duplicate confirmed fact identifier.")

    if not set(selection).issubset(originals):
        raise ValueError("Unknown confirmed documentary fact.")

    # Normalize collection order for deterministic fingerprints.
    ordered_originals = [
        deepcopy(originals[fact_id])
        for fact_id in sorted(originals)
    ]

    binding = {
        "binding_version": "ds4_ds3_review_integrity.v1",
        **identifiers,
        "confirm_document_link": True,
        "confirmed_fact_ids": sorted(selection),
        "original_fact_count": len(originals),
        "confirmed_fact_count": len(selection),
        "ds3_response_sha256": canonical_fingerprint(
            ds3_response
        ),
        "original_facts_sha256": canonical_fingerprint(
            ordered_originals
        ),
    }

    # Bind all identifiers, selection and source fingerprints.
    return {
        **binding,
        "binding_sha256": canonical_fingerprint(binding),
        "confirmation_origin": "caller_declared",
        "reviewer_authenticated": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
