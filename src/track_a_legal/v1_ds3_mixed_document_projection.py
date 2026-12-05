"""Minimized projection of verified and unverified documentary contexts."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds3_mixed_document_context import (
    build_ds3_mixed_document_context,
)
from src.track_a_legal.v1_ds3_review_trust import (
    ReviewTrustVerifier,
)


def _project_citation(
    source: dict[str, Any],
) -> dict[str, Any]:
    """Expose citation coordinates without raw documentary content."""

    citation = source["citation"]

    return {
        "citation_id": citation["citation_id"],
        "document_id": citation["document_id"],
        "page": citation["page"],
    }


def _project_fact(
    item: dict[str, Any],
    *,
    reviewed: bool,
) -> dict[str, Any]:
    """Project only explicitly authorized documentary attributes."""

    fact = (
        item["reviewed_fact"]
        if reviewed
        else item["fact"]
    )

    provenance = item["provenance"]
    assessment = item["assessment"]

    return {
        "fact_id": fact["fact_id"],
        "subject_id": fact["subject_id"],
        "document_id": fact["document_id"],
        "evidence_id": fact["evidence_id"],
        "field_name": fact["field_name"],
        "currency": provenance["currency"],
        "citations": {
            source: _project_citation(provenance[source])
            for source in (
                "monetary_source",
                "period_start_source",
                "period_end_source",
            )
        },
        "assessment": {
            "eligible_for_established_fact": assessment[
                "eligible_for_established_fact"
            ],
            "reasons": deepcopy(assessment["reasons"]),
        },
        "review_mode": (
            "reviewed" if reviewed else "unreviewed"
        ),
        "user_confirmed": fact["user_confirmed"],
        "confirmation_verified": reviewed,
        "official_authenticity_confirmed": False,
    }


def _project_document(
    context: dict[str, Any],
    *,
    reviewed: bool,
) -> dict[str, Any]:
    """Minimize documentary data without losing confirmation status."""

    facts = [
        _project_fact(item, reviewed=reviewed)
        for item in context["documentary_facts"]
    ]

    # Preserve unselected counts without exporting their raw values.
    original_count = (
        context["original_fact_count"]
        if reviewed
        else len(facts)
    )

    unselected_count = (
        len(context["unselected_fact_ids"])
        if reviewed
        else 0
    )

    return {
        "document_id": context["document_id"],
        "subject_id": context["subject_id"],
        "review_mode": (
            "reviewed" if reviewed else "unreviewed"
        ),
        "association_status": context["association_status"],
        "assessment_status": context["assessment_status"],
        "original_fact_count": original_count,
        "projected_fact_count": len(facts),
        "confirmed_fact_count": (
            len(facts) if reviewed else 0
        ),
        "unselected_fact_count": unselected_count,
        "documentary_facts": facts,
        "user_confirmed": reviewed,
        "confirmation_verified": reviewed,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }



from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


def build_ds3_mixed_document_projection(
    *,
    expected_context_sha256: str | None = None,
    request: dict[str, Any],
    analysis: dict[str, Any],
    documents: list[dict[str, Any]],
    verifier: ReviewTrustVerifier | None = None,
) -> dict[str, Any]:
    """Reconstruct the trusted context before projecting report data."""

    # Never accept a prebuilt context supplied by the caller.
    context = build_ds3_mixed_document_context(
        request=request,
        analysis=analysis,
        documents=documents,
        verifier=verifier,
    )


    # Compare the full reconstructed context before projection.
    if expected_context_sha256 is not None:

        if canonical_fingerprint(context) != (
            expected_context_sha256
        ):
            raise ValueError(
                "Prevalidated documentary context integrity mismatch."
            )

    return _project_validated_context(context)


def _project_validated_context(context):
    """Project an already validated internal context."""


    projected_documents = []

    unreviewed = context["unreviewed_context"]
    reviewed = context["reviewed_context"]

    if unreviewed is not None:

        projected_documents.extend(
            _project_document(
                document,
                reviewed=False,
            )
            for document in unreviewed["documents"]
        )

    if reviewed is not None:

        projected_documents.extend(
            _project_document(
                document,
                reviewed=True,
            )
            for document in reviewed["documents"]
        )

    # Produce deterministic document and fact ordering.
    projected_documents.sort(
        key=lambda item: item["document_id"]
    )

    for document in projected_documents:

        document["documentary_facts"].sort(
            key=lambda item: item["fact_id"]
        )

    projected_count = sum(
        document["projected_fact_count"]
        for document in projected_documents
    )

    confirmed_count = sum(
        document["confirmed_fact_count"]
        for document in projected_documents
    )

    # Prevent omissions during projection.
    if len(projected_documents) != context["document_count"]:
        raise ValueError(
            "Projected documentary coverage mismatch."
        )

    if projected_count != (
        context["confirmed_fact_count"]
        + context["unconfirmed_fact_count"]
    ):
        raise ValueError(
            "Projected documentary fact coverage mismatch."
        )

    if confirmed_count != context["confirmed_fact_count"]:
        raise ValueError(
            "Projected confirmation coverage mismatch."
        )

    # Explicit allowlist: never copy the internal context wholesale.
    return {
        "projection_version": (
            "ds4_ds3_mixed_document_projection.v1"
        ),
        "case_id": context["case_id"],
        "request_id": context["request_id"],
        "review_mode": context["review_mode"],
        "document_count": context["document_count"],
        "reviewed_document_count": context[
            "reviewed_document_count"
        ],
        "unreviewed_document_count": context[
            "unreviewed_document_count"
        ],
        "original_fact_count": context["original_fact_count"],
        "projected_fact_count": projected_count,
        "confirmed_fact_count": confirmed_count,
        "unconfirmed_fact_count": context[
            "unconfirmed_fact_count"
        ],
        "unselected_fact_count": context[
            "unselected_fact_count"
        ],
        "all_documents_reviewed": context[
            "all_documents_reviewed"
        ],
        "documents": projected_documents,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
