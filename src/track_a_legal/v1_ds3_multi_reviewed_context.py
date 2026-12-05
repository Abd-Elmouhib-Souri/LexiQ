"""Build a multi-document context from independently verified reviews."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds3_legal_context import (
    _index_unique,
    _require_identifier,
)
from src.track_a_legal.v1_ds3_reviewed_context import (
    build_ds3_reviewed_context,
)
from src.track_a_legal.v1_ds3_review_trust import (
    ReviewTrustVerifier,
    ReviewTrustError,
)


def build_ds3_multi_reviewed_context(
    *,
    request: dict[str, Any],
    analysis: dict[str, Any],
    documents: list[dict[str, Any]],
    verifier: ReviewTrustVerifier | None = None,
) -> dict[str, Any]:
    """Combine independently reviewed documents in one DS4 case."""

    # Require a trusted backend before consuming reviewed documents.
    if verifier is None or not callable(verifier):
        raise ReviewTrustError(
            "Trusted review verifier required."
        )

    if not isinstance(request, dict):
        raise ValueError("Invalid DS4 request.")

    if not isinstance(analysis, dict):
        raise ValueError("Invalid DS4 analysis.")

    if not isinstance(documents, list) or not documents:
        raise ValueError("Missing reviewed documents.")

    # Protect original inputs.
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

    # Reject ambiguous global identifiers.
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
        "reviewed documentary fact",
    )

    assessments = _index_unique(
        analysis.get("document_fact_assessments", []),
        "fact_id",
        "documentary assessment",
    )

    if not facts:
        raise ValueError("Missing reviewed documentary facts.")

    if set(facts) != set(assessments):
        raise ValueError(
            "Global reviewed assessment coverage mismatch."
        )

    # This mode accepts only explicitly reviewed facts.
    for fact in facts.values():

        if fact.get("user_confirmed") is not True:
            raise ValueError(
                "Unconfirmed fact in reviewed documentary context."
            )

    seen_documents = set()
    seen_reviews = set()
    covered_facts = set()

    organization_id = None
    prepared_documents = []

    required_fields = {
        "response",
        "subject_id",
        "document_links",
        "review_scope",
    }

    # Perform global structural checks before backend verification.
    for document in documents:

        if (
            not isinstance(document, dict)
            or set(document) != required_fields
        ):
            raise ValueError(
                "Invalid reviewed document structure."
            )

        response = document["response"]
        scope = document["review_scope"]

        if not isinstance(response, dict):
            raise ValueError("Invalid DS3 response.")

        if not isinstance(scope, dict):
            raise ValueError("Invalid human review scope.")

        document_id = _require_identifier(
            response.get("document_id"),
            "document_id",
        )

        review_id = _require_identifier(
            scope.get("review_id"),
            "review_id",
        )

        current_organization = _require_identifier(
            scope.get("organization_id"),
            "organization_id",
        )

        if document_id in seen_documents:
            raise ValueError(
                "Duplicate reviewed document identifier."
            )

        if review_id in seen_reviews:
            raise ValueError(
                "Duplicate human review identifier."
            )

        seen_documents.add(document_id)
        seen_reviews.add(review_id)

        # Prevent mixing reviews from different organizations.
        if organization_id is None:
            organization_id = current_organization

        elif organization_id != current_organization:
            raise ValueError(
                "Reviewed document organization mismatch."
            )

        # Select only facts belonging to this document.
        local_facts = [
            deepcopy(fact)
            for fact in facts.values()
            if fact.get("document_id") == document_id
        ]

        if not local_facts:
            raise ValueError(
                "No selected facts for reviewed document."
            )

        local_ids = {
            fact["fact_id"]
            for fact in local_facts
        }

        if covered_facts.intersection(local_ids):
            raise ValueError(
                "Overlapping reviewed documentary coverage."
            )

        covered_facts.update(local_ids)

        local_request = deepcopy(request)
        local_request["document_facts"] = local_facts

        local_analysis = {
            "case_id": case_id,
            "document_fact_assessments": [
                deepcopy(assessments[fact_id])
                for fact_id in sorted(local_ids)
            ],
        }

        prepared_documents.append({
            "request": local_request,
            "analysis": local_analysis,
            "ds3_response": response,
            "subject_id": document["subject_id"],
            "document_links": document["document_links"],
            "review_scope": scope,
        })

    # Reject omitted documents or uncovered selected facts.
    if covered_facts != set(facts):
        raise ValueError(
            "Incomplete multi-reviewed documentary coverage."
        )

    contexts = []
    original_fact_ids = set()
    original_count = 0
    confirmed_count = 0
    unselected_count = 0

    # Independently reconstruct and verify every document.
    for prepared in prepared_documents:

        context = build_ds3_reviewed_context(
            **prepared,
            verifier=verifier,
        )

        current_original_ids = {
            item["fact"]["fact_id"]
            for item in context["original_context"][
                "documentary_facts"
            ]
        }

        if original_fact_ids.intersection(
            current_original_ids
        ):
            raise ValueError(
                "Duplicate original fact across reviewed documents."
            )

        original_fact_ids.update(
            current_original_ids
        )

        original_count += context["original_fact_count"]
        confirmed_count += context["confirmed_fact_count"]
        unselected_count += len(
            context["unselected_fact_ids"]
        )

        contexts.append(deepcopy(context))

    # Validate final aggregate coverage.
    if confirmed_count != len(facts):
        raise ValueError(
            "Inconsistent confirmed documentary count."
        )

    if original_count != len(original_fact_ids):
        raise ValueError(
            "Inconsistent original documentary count."
        )

    if original_count != confirmed_count + unselected_count:
        raise ValueError(
            "Inconsistent reviewed documentary accounting."
        )

    # Return an internal context, never a public report.
    return {
        "context_version": (
            "ds4_ds3_multi_reviewed_context.v1"
        ),
        "case_id": case_id,
        "request_id": request_id,
        "organization_id": organization_id,
        "association_status": "human_review_verified",
        "assessment_status": (
            "pending_authenticity_verification"
        ),
        "document_count": len(contexts),
        "original_fact_count": original_count,
        "confirmed_fact_count": confirmed_count,
        "unselected_fact_count": unselected_count,
        "documents": contexts,
        "confirmation_origin": "trusted_backend_verifier",
        "reviewer_authenticated": True,
        "reviewer_authorized": True,
        "user_confirmed": True,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
