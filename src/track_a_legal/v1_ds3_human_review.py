"""Validate documentary transformations after human review."""

import json
from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds3_legal_context import (
    _index_unique,
    _require_identifier,
)
from src.track_a_legal.v1_document_fact_validation import (
    assess_document_fact,
)


def validate_reviewed_document_facts(
    original_facts: list[dict[str, Any]],
    reviewed_facts: list[dict[str, Any]],
    confirmed_fact_ids: list[str],
    confirm_document_link: bool,
) -> dict[str, Any]:
    """Check review consistency without authenticating the reviewer."""

    # Require explicit confirmation of the documentary association.
    if confirm_document_link is not True:
        raise ValueError("Explicit document link confirmation required.")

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

    # Reject duplicate or malformed documentary records.
    originals = _index_unique(
        original_facts,
        "fact_id",
        "original documentary fact",
    )

    reviewed = _index_unique(
        reviewed_facts,
        "fact_id",
        "reviewed documentary fact",
    )

    selected_ids = set(selection)

    if not selected_ids.issubset(originals):
        raise ValueError("Unknown confirmed documentary fact.")

    if set(reviewed) != selected_ids:
        raise ValueError("Reviewed documentary coverage mismatch.")

    validated = []

    for fact_id, original in originals.items():

        # Never accept preconfirmed source facts.
        if original.get("user_confirmed") is not False:
            raise ValueError("Unexpected original confirmation.")

        if fact_id not in selected_ids:
            continue

        expected = deepcopy(original)

        # Apply only transformations allowed by the DS1 workflow.
        expected["user_confirmed"] = True

        warnings = expected.get("warnings")

        if not isinstance(warnings, list):
            raise ValueError("Invalid documentary warnings.")

        expected["warnings"] = [
            warning
            for warning in warnings
            if warning != "USER_CONFIRMATION_REQUIRED"
        ]

        # Compare the complete fact without numeric boolean coercion.
        try:
            expected_json = json.dumps(
                expected,
                sort_keys=True,
                allow_nan=False,
            )

            reviewed_json = json.dumps(
                reviewed[fact_id],
                sort_keys=True,
                allow_nan=False,
            )

        except (TypeError, ValueError) as exc:
            raise ValueError(
                "Invalid reviewed documentary structure."
            ) from exc

        if expected_json != reviewed_json:
            raise ValueError("Unauthorized documentary transformation.")

        # Preserve the DS4 preliminary eligibility requirements.
        assessment = assess_document_fact(expected)

        if not assessment["eligible_for_established_fact"]:
            raise ValueError("Documentary fact is not reviewable.")

        validated.append({
            "original_fact": deepcopy(original),
            "reviewed_fact": deepcopy(expected),
            "assessment": deepcopy(assessment),
        })

    return {
        "review_version": "ds4_ds3_human_review.v1",
        "review_consistency_validated": True,
        "confirmation_origin": "caller_declared",
        "reviewer_authenticated": False,
        "original_fact_count": len(originals),
        "confirmed_fact_count": len(validated),
        "unselected_fact_ids": [
            fact_id
            for fact_id in originals
            if fact_id not in selected_ids
        ],
        "validated_facts": validated,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
