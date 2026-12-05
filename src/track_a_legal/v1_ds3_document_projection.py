"""Minimal documentary projection for DS4 preliminary deliverables."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds3_multi_document_context import (
    build_ds3_multi_document_context,
)


def build_ds3_document_projection(
    request: dict[str, Any],
    analysis: dict[str, Any],
    documents: list[dict[str, Any]],
) -> dict[str, Any]:
    """Expose validated documentary references without raw DS3 payloads."""

    # Rebuild the validated internal context before projection.
    context = build_ds3_multi_document_context(
        request=request,
        analysis=analysis,
        documents=documents,
    )

    projected_documents = []

    for document in context["documents"]:
        projected_facts = []

        for item in document["documentary_facts"]:
            fact = item["fact"]
            assessment = item["assessment"]
            provenance = item["provenance"]

            # Preserve citation identifiers and page references only.
            citations = {}

            for source_name in (
                "monetary_source",
                "period_start_source",
                "period_end_source",
            ):
                citation = provenance[source_name]["citation"]

                citations[source_name] = {
                    "citation_id": citation.get("citation_id"),
                    "document_id": citation.get("document_id"),
                    "page": citation.get("page"),
                }

            # Explicit allowlist: exclude raw fields and excerpts.
            projected_facts.append({
                "fact_id": fact["fact_id"],
                "subject_id": fact["subject_id"],
                "document_id": fact["document_id"],
                "evidence_id": fact["evidence_id"],
                "field_name": fact["field_name"],
                "currency": provenance["currency"],
                "citations": citations,
                "assessment": {
                    "eligible_for_established_fact":
                        assessment["eligible_for_established_fact"],
                    "reasons": deepcopy(assessment["reasons"]),
                },
                "user_confirmed": False,
                "official_authenticity_confirmed": False,
            })

        projected_documents.append({
            "document_id": document["document_id"],
            "subject_id": document["subject_id"],
            "association_status": document["association_status"],
            "assessment_status": document["assessment_status"],
            "fact_count": len(projected_facts),
            "documentary_facts": projected_facts,
        })

    return {
        "projection_version": "ds4_ds3_document_projection.v1",
        "case_id": context["case_id"],
        "association_status": context["association_status"],
        "assessment_status": context["assessment_status"],
        "document_count": context["document_count"],
        "fact_count": context["fact_count"],
        "documents": projected_documents,
        "official_authenticity_confirmed": False,
        "user_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
