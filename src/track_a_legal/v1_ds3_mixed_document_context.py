"""Unified context for reviewed and unreviewed DS3 documents."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds3_legal_context import (
    _index_unique,
    _require_identifier,
)
from src.track_a_legal.v1_ds3_multi_document_context import (
    build_ds3_multi_document_context,
)
from src.track_a_legal.v1_ds3_multi_reviewed_context import (
    build_ds3_multi_reviewed_context,
)
from src.track_a_legal.v1_ds3_review_trust import (
    ReviewTrustVerifier,
    ReviewTrustError,
)


def build_ds3_mixed_document_context(
    *,
    request: dict[str, Any],
    analysis: dict[str, Any],
    documents: list[dict[str, Any]],
    verifier: ReviewTrustVerifier | None = None,
) -> dict[str, Any]:
    """Combine documentary modes without transferring confirmation."""

    if not isinstance(request, dict):
        raise ValueError("Invalid DS4 request.")

    if not isinstance(analysis, dict):
        raise ValueError("Invalid DS4 analysis.")

    if not isinstance(documents, list):
        raise ValueError("Invalid documentary collection.")

    # Preserve original inputs.
    request = deepcopy(request)
    analysis = deepcopy(analysis)
    documents = deepcopy(documents)

    case_id = _require_identifier(
        request.get("case_id"), "case_id"
    )

    request_id = _require_identifier(
        request.get("request_id"), "request_id"
    )

    if analysis.get("case_id") != case_id:
        raise ValueError("DS4 analysis case_id mismatch.")

    # Validate global identifiers and assessment coverage.
    _index_unique(
        request.get("parties", []),
        "party_id",
        "party",
    )

    _index_unique(
        request.get("evidence", []),
        "evidence_id",
        "evidence",
    )

    facts = _index_unique(
        request.get("document_facts", []),
        "fact_id",
        "documentary fact",
    )

    assessments = _index_unique(
        analysis.get("document_fact_assessments", []),
        "fact_id",
        "documentary assessment",
    )

    if set(facts) != set(assessments):
        raise ValueError(
            "Global documentary assessment coverage mismatch."
        )

    reviewed_documents = []
    unreviewed_documents = []

    reviewed_ids = set()
    unreviewed_ids = set()
    seen_documents = set()

    base_fields = {
        "response",
        "subject_id",
        "document_links",
    }

    # Explicitly classify every document before verification.
    for document in documents:

        if not isinstance(document, dict):
            raise ValueError("Invalid documentary structure.")

        mode = document.get("review_mode")

        if mode not in ("reviewed", "unreviewed"):
            raise ValueError("Invalid documentary review mode.")

        expected_fields = base_fields | {"review_mode"}

        if mode == "reviewed":
            expected_fields |= {"review_scope"}

        if set(document) != expected_fields:
            raise ValueError(
                "Invalid documentary mode structure."
            )

        response = document["response"]

        if not isinstance(response, dict):
            raise ValueError("Invalid DS3 response.")

        document_id = _require_identifier(
            response.get("document_id"),
            "document_id",
        )

        if document_id in seen_documents:
            raise ValueError(
                "Duplicate document across documentary modes."
            )

        seen_documents.add(document_id)

        local_facts = [
            fact
            for fact in facts.values()
            if fact.get("document_id") == document_id
        ]

        if not local_facts:
            raise ValueError(
                "No facts for supplied documentary source."
            )

        local_ids = {
            fact["fact_id"]
            for fact in local_facts
        }

        prepared = deepcopy(document)
        prepared.pop("review_mode")

        if mode == "reviewed":

            # Never infer a review from a caller-supplied flag.
            if any(
                fact.get("user_confirmed") is not True
                for fact in local_facts
            ):
                raise ValueError(
                    "Unconfirmed fact in reviewed document."
                )

            reviewed_documents.append(prepared)
            reviewed_ids.update(local_ids)

        else:

            if any(
                fact.get("user_confirmed") is not False
                for fact in local_facts
            ):
                raise ValueError(
                    "Confirmed fact in unreviewed document."
                )

            unreviewed_documents.append(prepared)
            unreviewed_ids.update(local_ids)

    # Require exact coverage across both documentary modes.
    if reviewed_ids.intersection(unreviewed_ids):
        raise ValueError(
            "Overlapping documentary mode coverage."
        )

    if reviewed_ids | unreviewed_ids != set(facts):
        raise ValueError(
            "Incomplete mixed documentary coverage."
        )

    if reviewed_documents and (
        verifier is None or not callable(verifier)
    ):
        raise ReviewTrustError(
            "Trusted review verifier required."
        )

    def prepare_subset(fact_ids):
        """Build isolated inputs for existing context validators."""

        local_request = deepcopy(request)

        local_request["document_facts"] = [
            deepcopy(fact)
            for fact_id, fact in facts.items()
            if fact_id in fact_ids
        ]

        local_analysis = {
            "case_id": case_id,
            "document_fact_assessments": [
                deepcopy(assessments[fact_id])
                for fact_id in sorted(fact_ids)
            ],
        }

        return local_request, local_analysis

    unreviewed_context = None
    reviewed_context = None

    # Validate unreviewed documents before invoking the backend.
    if unreviewed_documents:

        local_request, local_analysis = prepare_subset(
            unreviewed_ids
        )

        unreviewed_context = (
            build_ds3_multi_document_context(
                request=local_request,
                analysis=local_analysis,
                documents=unreviewed_documents,
            )
        )

    # Independently verify every reviewed document.
    if reviewed_documents:

        local_request, local_analysis = prepare_subset(
            reviewed_ids
        )

        reviewed_context = (
            build_ds3_multi_reviewed_context(
                request=local_request,
                analysis=local_analysis,
                documents=reviewed_documents,
                verifier=verifier,
            )
        )

    # Validate uniqueness of original facts across both modes.
    original_ids = []

    if unreviewed_context is not None:

        for context in unreviewed_context["documents"]:

            original_ids.extend(
                item["fact"]["fact_id"]
                for item in context["documentary_facts"]
            )

    if reviewed_context is not None:

        for context in reviewed_context["documents"]:

            original_ids.extend(
                item["fact"]["fact_id"]
                for item in context["original_context"][
                    "documentary_facts"
                ]
            )

    if len(original_ids) != len(set(original_ids)):
        raise ValueError(
            "Duplicate original fact across documentary modes."
        )

    confirmed_count = len(reviewed_ids)
    unconfirmed_count = len(unreviewed_ids)

    unselected_count = (
        reviewed_context["unselected_fact_count"]
        if reviewed_context is not None
        else 0
    )

    if len(original_ids) != (
        confirmed_count
        + unconfirmed_count
        + unselected_count
    ):
        raise ValueError(
            "Inconsistent mixed documentary accounting."
        )

    # Preserve the exact aggregate mode without implicit promotion.
    if reviewed_documents and unreviewed_documents:
        review_mode = "mixed"

    elif reviewed_documents:
        review_mode = "reviewed"

    elif unreviewed_documents:
        review_mode = "unreviewed"

    else:
        review_mode = "not_provided"

    return {
        "context_version": (
            "ds4_ds3_mixed_document_context.v1"
        ),
        "case_id": case_id,
        "request_id": request_id,
        "review_mode": review_mode,
        "document_count": len(documents),
        "reviewed_document_count": len(
            reviewed_documents
        ),
        "unreviewed_document_count": len(
            unreviewed_documents
        ),
        "original_fact_count": len(original_ids),
        "confirmed_fact_count": confirmed_count,
        "unconfirmed_fact_count": unconfirmed_count,
        "unselected_fact_count": unselected_count,
        "reviewed_context": deepcopy(reviewed_context),
        "unreviewed_context": deepcopy(unreviewed_context),
        "all_documents_reviewed": (
            bool(documents) and not unreviewed_documents
        ),
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
