"""Explicit documentary review details for authorized preliminary review."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_document_fact_validation import (
    assess_document_fact,
    classify_document_confidence,
)


def _index_unique(items: list, label: str) -> dict:
    """Index documentary items without accepting duplicate identifiers."""

    if not isinstance(items, list):
        raise ValueError(f"Invalid {label} collection.")

    indexed = {}

    for item in items:
        if not isinstance(item, dict):
            raise ValueError(f"Invalid {label} item.")

        fact_id = item.get("fact_id")

        if not isinstance(fact_id, str) or not fact_id.strip():
            raise ValueError(f"Invalid {label} fact_id.")

        if fact_id in indexed:
            raise ValueError(f"Duplicate {label} fact_id.")

        indexed[fact_id] = item

    return indexed


def build_document_review_details(
    request: dict[str, Any],
    analysis: dict[str, Any],
) -> list[dict[str, Any]]:
    """Restore original documentary references for explicit review.

    This projection contains potentially sensitive values and warnings.
    It must not be included in minimized reports by default.
    Caller authorization is required outside this helper.
    """

    # Reject invalid or inconsistent case inputs.
    if not isinstance(request, dict) or not isinstance(analysis, dict):
        raise ValueError("Invalid documentary review inputs.")

    case_id = request.get("case_id")

    if (
        not isinstance(case_id, str)
        or not case_id.strip()
        or analysis.get("case_id") != case_id
    ):
        raise ValueError("Documentary review case mismatch.")

    # Index original facts and assessments independently.
    facts = _index_unique(
        request.get("document_facts", []),
        "document fact",
    )

    assessments = _index_unique(
        analysis.get("document_fact_assessments", []),
        "document assessment",
    )

    # Require complete one-to-one coverage.
    if set(facts) != set(assessments):
        raise ValueError("Documentary review coverage mismatch.")

    details = []

    for fact_id, fact in facts.items():

        # Recompute qualification instead of trusting copied assessments.
        expected = assess_document_fact(fact)

        if assessments[fact_id] != expected:
            raise ValueError("Documentary assessment mismatch.")

        # Preserve only explicitly selected original fields.
        details.append({
            "fact_id": fact_id,
            "subject_id": deepcopy(fact.get("subject_id")),
            "evidence_id": deepcopy(fact.get("evidence_id")),
            "document_id": deepcopy(fact.get("document_id")),
            "field_name": deepcopy(fact.get("field_name")),
            "reported_value": deepcopy(fact.get("value")),
            "confidence": deepcopy(fact.get("confidence")),
            "confidence_status": classify_document_confidence(
                fact.get("confidence")
            ),
            "user_confirmed": fact.get("user_confirmed") is True,
            "citation": deepcopy(fact.get("citation")),
            "original_warnings": deepcopy(fact.get("warnings", [])),
            "value_status": "reported_not_authenticated",
            "official_authenticity_confirmed": False,
            "assessment": deepcopy(expected),
        })

    return details
