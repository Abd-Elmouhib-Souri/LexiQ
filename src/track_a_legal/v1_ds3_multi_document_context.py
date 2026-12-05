"""Secure multi-document context for DS4 preliminary deliverables."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds3_legal_context import (
    build_ds3_legal_context,
    _index_unique,
    _require_identifier,
)


def build_ds3_multi_document_context(
    request: dict[str, Any],
    analysis: dict[str, Any],
    documents: list[dict[str, Any]],
) -> dict[str, Any]:
    """Aggregate independently validated documentary contexts."""

    if not isinstance(request, dict):
        raise ValueError("Invalid DS4 request.")

    if not isinstance(analysis, dict):
        raise ValueError("Invalid DS4 analysis.")

    if not isinstance(documents, list):
        raise ValueError("Invalid DS3 documents collection.")

    case_id = _require_identifier(
        request.get("case_id"), "DS4 case_id"
    )

    if analysis.get("case_id") != case_id:
        raise ValueError("DS4 analysis case_id mismatch.")

    # Protect the original inputs.
    request = deepcopy(request)
    analysis = deepcopy(analysis)
    documents = deepcopy(documents)

    # Validate global party and evidence identifiers.
    _index_unique(
        request.get("parties", []), "party_id", "party"
    )

    _index_unique(
        request.get("evidence", []), "evidence_id", "evidence"
    )

    request_facts = _index_unique(
        request.get("document_facts", []),
        "fact_id",
        "request documentary fact",
    )

    assessments = _index_unique(
        analysis.get("document_fact_assessments", []),
        "fact_id",
        "documentary assessment",
    )

    if set(request_facts) != set(assessments):
        raise ValueError("Global documentary coverage mismatch.")

    seen_document_ids = set()
    seen_fact_ids = set()
    contexts = []

    for document in documents:
        # Require explicit documentary association metadata.
        if not isinstance(document, dict):
            raise ValueError("Invalid DS3 document entry.")

        if set(document) != {
            "response",
            "subject_id",
            "document_links",
        }:
            raise ValueError("Invalid DS3 document entry fields.")

        response = document["response"]

        if not isinstance(response, dict):
            raise ValueError("Invalid DS3 response.")

        document_id = _require_identifier(
            response.get("document_id"), "document_id"
        )

        # Reject duplicates and conflicting document versions.
        if document_id in seen_document_ids:
            raise ValueError("Duplicate DS3 document identifier.")

        seen_document_ids.add(document_id)

        # Select only facts explicitly belonging to this document.
        local_facts = [
            deepcopy(fact)
            for fact in request_facts.values()
            if fact.get("document_id") == document_id
        ]

        if not local_facts:
            raise ValueError("DS3 document without associated facts.")

        local_ids = {
            fact["fact_id"] for fact in local_facts
        }

        if seen_fact_ids.intersection(local_ids):
            raise ValueError("Duplicate cross-document fact.")

        local_request = deepcopy(request)
        local_request["document_facts"] = local_facts

        local_analysis = deepcopy(analysis)
        local_analysis["document_fact_assessments"] = [
            deepcopy(assessments[fact_id])
            for fact_id in request_facts
            if fact_id in local_ids
        ]

        # Reuse the qualified single-document validator.
        context = build_ds3_legal_context(
            request=local_request,
            analysis=local_analysis,
            ds3_response=response,
            subject_id=document["subject_id"],
            document_links=document["document_links"],
        )

        contexts.append(context)
        seen_fact_ids.update(local_ids)

    # Never silently omit documentary facts.
    if seen_fact_ids != set(request_facts):
        raise ValueError("Incomplete multi-document fact coverage.")

    return {
        "context_version": "ds4_ds3_multi_document_context.v1",
        "case_id": case_id,
        "association_status": "caller_declared",
        "assessment_status": (
            "pending_verification"
            if contexts else "not_provided"
        ),
        "document_count": len(contexts),
        "fact_count": len(seen_fact_ids),
        "documents": contexts,
        "official_authenticity_confirmed": False,
        "user_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
