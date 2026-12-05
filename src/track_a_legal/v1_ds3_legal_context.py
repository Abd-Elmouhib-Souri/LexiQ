"""Secure documentary context for preliminary DS4 legal deliverables."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.tools.ds3_v2_contract_validation import (
    validate_ds3_live_response,
)
from src.track_a_legal.tools.ds3_v1_document_facts import (
    convert_ds3_facts_to_v1,
)
from src.track_a_legal.tools.ds3_document_provenance import (
    build_document_provenance,
)
from src.track_a_legal.v1_document_fact_validation import (
    assess_document_fact,
)


def _require_identifier(value: Any, label: str) -> str:
    """Reject missing or malformed identifiers."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Invalid {label}.")

    return value


def _index_unique(items, key, label):
    """Index records without silently accepting duplicate identifiers."""

    if not isinstance(items, list):
        raise ValueError(f"Invalid {label} collection.")

    indexed = {}

    for item in items:
        if not isinstance(item, dict):
            raise ValueError(f"Invalid {label} record.")

        identifier = _require_identifier(item.get(key), key)

        if identifier in indexed:
            raise ValueError(f"Duplicate {label} identifier.")

        indexed[identifier] = item

    return indexed


def build_ds3_legal_context(
    request: dict[str, Any],
    analysis: dict[str, Any],
    ds3_response: dict[str, Any],
    subject_id: str,
    document_links: dict[str, Any],
) -> dict[str, Any]:
    """Rebuild documentary provenance without certifying authenticity."""

    if not isinstance(request, dict):
        raise ValueError("Invalid DS4 request.")

    if not isinstance(analysis, dict):
        raise ValueError("Invalid DS4 analysis.")

    if not isinstance(ds3_response, dict):
        raise ValueError("Invalid DS3 response.")

    if not isinstance(document_links, dict):
        raise ValueError("Invalid document links.")

    case_id = _require_identifier(
        request.get("case_id"), "DS4 case_id"
    )

    subject_id = _require_identifier(subject_id, "subject_id")

    # Prevent documentary information from crossing case boundaries.
    if analysis.get("case_id") != case_id:
        raise ValueError("DS4 analysis case_id mismatch.")

    # Protect all original inputs from mutation.
    request = deepcopy(request)
    analysis = deepcopy(analysis)
    ds3_response = deepcopy(ds3_response)
    document_links = deepcopy(document_links)

    # Require a strictly validated LIVE documentary response.
    validate_ds3_live_response(
        ds3_response,
        expected_case_id=case_id,
    )

    document_id = _require_identifier(
        ds3_response.get("document_id"), "document_id"
    )

    # Require the documentary subject to belong to the DS4 case.
    parties_index = _index_unique(
        request.get("parties", []),
        "party_id",
        "party",
    )

    if subject_id not in parties_index:
        raise ValueError("Unknown documentary subject in DS4 case.")

    # Reject duplicate evidence identifiers before association.
    evidence = request.get("evidence", [])

    evidence_index = _index_unique(
        evidence, "evidence_id", "evidence"
    )

    # Reconstruct facts exclusively from original DS3 data.
    converted = convert_ds3_facts_to_v1(
        ds3_response=ds3_response,
        subject_id=subject_id,
        evidence=evidence,
        document_links=document_links,
    )

    if not converted:
        raise ValueError("No usable DS3 documentary facts.")

    converted_index = _index_unique(
        converted, "fact_id", "converted fact"
    )

    # Rebuild provenance without inventing documentary information.
    provenance = build_document_provenance(
        ds3_response,
        subject_id,
    )

    expected_ids = set(converted_index)

    if not expected_ids.issubset(provenance):
        raise ValueError("Missing DS3 documentary provenance.")

    unexpected_ids = set(provenance) - expected_ids

    if any(
        provenance[fact_id].get("currency") in (None, "TND")
        for fact_id in unexpected_ids
    ):
        raise ValueError("Unexpected DS3 documentary provenance.")

    # Keep only facts accepted by the Track A v1 converter.
    provenance = {
        fact_id: deepcopy(provenance[fact_id])
        for fact_id in converted_index
    }

    # Compare documentary facts with the prepared DS4 request.
    request_facts = _index_unique(
        request.get("document_facts", []),
        "fact_id",
        "request documentary fact",
    )

    if set(request_facts) != expected_ids:
        raise ValueError("DS4 documentary fact coverage mismatch.")

    # Compare assessments with the actual DS4 analysis.
    assessments = _index_unique(
        analysis.get("document_fact_assessments", []),
        "fact_id",
        "documentary assessment",
    )

    if set(assessments) != expected_ids:
        raise ValueError("DS4 documentary assessment coverage mismatch.")

    documentary_facts = []

    for fact_id, fact in converted_index.items():
        if request_facts[fact_id] != fact:
            raise ValueError("Inconsistent DS4 documentary fact.")

        evidence_id = fact["evidence_id"]

        if evidence_id not in evidence_index:
            raise ValueError("Unknown documentary evidence.")

        if fact["document_id"] != document_id:
            raise ValueError("Documentary fact document_id mismatch.")

        if fact["subject_id"] != subject_id:
            raise ValueError("Documentary fact subject_id mismatch.")

        # Recompute preliminary eligibility instead of trusting it.
        expected_assessment = assess_document_fact(fact)

        if assessments[fact_id] != expected_assessment:
            raise ValueError("Inconsistent documentary assessment.")

        item = provenance[fact_id]

        if (
            item.get("document_id") != document_id
            or item.get("subject_id") != subject_id
            or item.get("fact_id") != fact_id
            or item.get("currency") != "TND"
        ):
            raise ValueError("Inconsistent documentary provenance.")

        # Never infer authenticity or user confirmation.
        if item.get("official_authenticity_confirmed") is not False:
            raise ValueError("Unauthorized authenticity confirmation.")

        if item.get("user_confirmed") is not False:
            raise ValueError("Unauthorized user confirmation.")

        item["evidence_id"] = evidence_id

        documentary_facts.append({
            "fact": deepcopy(fact),
            "assessment": deepcopy(expected_assessment),
            "provenance": deepcopy(item),
        })

    # Preserve original source data for internal revalidation.
    return {
        "context_version": "ds4_ds3_legal_context.v1",
        "case_id": case_id,
        "document_id": document_id,
        "subject_id": subject_id,
        "association_status": "caller_declared",
        "assessment_status": "pending_verification",
        "original_ds3_response": deepcopy(ds3_response),
        "original_document_links": deepcopy(document_links),
        "documentary_facts": documentary_facts,
        "official_authenticity_confirmed": False,
        "user_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
