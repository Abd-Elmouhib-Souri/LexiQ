"""Build a trusted human-reviewed documentary context."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds3_legal_context import (
    _index_unique,
    _require_identifier,
    build_ds3_legal_context,
)
from src.track_a_legal.tools.ds3_v2_contract_validation import (
    validate_ds3_live_response,
)
from src.track_a_legal.tools.ds3_v1_document_facts import (
    convert_ds3_facts_to_v1,
)
from src.track_a_legal.v1_document_fact_validation import (
    assess_document_fact,
)
from src.track_a_legal.v1_ds3_human_review import (
    validate_reviewed_document_facts,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)
from src.track_a_legal.v1_ds3_review_trust import (
    ReviewTrustVerifier,
    ReviewTrustError,
    verify_review_trust,
)


def build_ds3_reviewed_context(
    *,
    request: dict[str, Any],
    analysis: dict[str, Any],
    ds3_response: dict[str, Any],
    subject_id: str,
    document_links: dict[str, Any],
    review_scope: dict[str, Any],
    verifier: ReviewTrustVerifier | None = None,
) -> dict[str, Any]:
    """Reconstruct and verify a single human-reviewed document."""

    # Fail closed before processing documentary data.
    if verifier is None or not callable(verifier):
        raise ReviewTrustError(
            "Trusted review verifier required."
        )

    if not all(
        isinstance(item, dict)
        for item in (
            request,
            analysis,
            ds3_response,
            document_links,
            review_scope,
        )
    ):
        raise ValueError("Invalid reviewed context inputs.")

    # Protect all original inputs.
    request = deepcopy(request)
    analysis = deepcopy(analysis)
    ds3_response = deepcopy(ds3_response)
    document_links = deepcopy(document_links)
    review_scope = deepcopy(review_scope)

    case_id = _require_identifier(
        request.get("case_id"), "case_id"
    )

    request_id = _require_identifier(
        request.get("request_id"), "request_id"
    )

    if analysis.get("case_id") != case_id:
        raise ValueError("DS4 analysis case_id mismatch.")

    # Validate the review scope independently.
    required_scope = {
        "review_id",
        "organization_id",
        "user_id",
        "role",
        "confirmed_fact_ids",
        "confirm_document_link",
    }

    if set(review_scope) != required_scope:
        raise ValueError("Invalid human review scope.")

    for field in (
        "review_id",
        "organization_id",
        "user_id",
        "role",
    ):
        _require_identifier(review_scope[field], field)

    # Validate the original LIVE documentary response.
    validate_ds3_live_response(
        ds3_response,
        expected_case_id=case_id,
    )

    document_id = _require_identifier(
        ds3_response.get("document_id"),
        "document_id",
    )

    subject_id = _require_identifier(
        subject_id,
        "subject_id",
    )

    parties = _index_unique(
        request.get("parties", []),
        "party_id",
        "party",
    )

    if subject_id not in parties:
        raise ValueError(
            "Unknown documentary subject in DS4 case."
        )

    evidence = request.get("evidence", [])

    evidence_index = _index_unique(
        evidence,
        "evidence_id",
        "evidence",
    )

    if set(document_links) != {document_id}:
        raise ValueError("Invalid reviewed document links.")

    evidence_id = _require_identifier(
        document_links[document_id],
        "evidence_id",
    )

    if evidence_id not in evidence_index:
        raise ValueError("Unknown documentary evidence.")

    # Reconstruct all original facts directly from DS3.
    original_facts = convert_ds3_facts_to_v1(
        ds3_response=ds3_response,
        subject_id=subject_id,
        evidence=evidence,
        document_links=document_links,
    )

    if not original_facts:
        raise ValueError(
            "No usable DS3 documentary facts."
        )

    # Reuse P6 to reconstruct full original provenance.
    original_request = deepcopy(request)

    original_request["document_facts"] = deepcopy(
        original_facts
    )

    original_analysis = {
        "case_id": case_id,
        "document_fact_assessments": [
            assess_document_fact(fact)
            for fact in original_facts
        ],
    }

    original_context = build_ds3_legal_context(
        request=original_request,
        analysis=original_analysis,
        ds3_response=ds3_response,
        subject_id=subject_id,
        document_links=document_links,
    )

    # Validate the exact transformations authorized by human review.
    reviewed_facts = request.get("document_facts", [])

    review = validate_reviewed_document_facts(
        original_facts=original_facts,
        reviewed_facts=reviewed_facts,
        confirmed_fact_ids=review_scope[
            "confirmed_fact_ids"
        ],
        confirm_document_link=review_scope[
            "confirm_document_link"
        ],
    )

    # Verify the actual DS4 documentary assessments.
    assessments = _index_unique(
        analysis.get("document_fact_assessments", []),
        "fact_id",
        "documentary assessment",
    )

    expected_assessments = {
        item["reviewed_fact"]["fact_id"]: item["assessment"]
        for item in review["validated_facts"]
    }

    if set(assessments) != set(expected_assessments):
        raise ValueError(
            "Reviewed documentary assessment coverage mismatch."
        )

    for fact_id, expected in expected_assessments.items():

        if canonical_fingerprint(
            assessments[fact_id]
        ) != canonical_fingerprint(expected):

            raise ValueError(
                "Inconsistent reviewed documentary assessment."
            )

    # Bind the review to the reconstructed documentary data.
    integrity_inputs = {
        "case_id": case_id,
        "request_id": request_id,
        "review_id": review_scope["review_id"],
        "organization_id": review_scope["organization_id"],
        "user_id": review_scope["user_id"],
        "role": review_scope["role"],
        "document_id": document_id,
        "subject_id": subject_id,
        "evidence_id": evidence_id,
        "ds3_response": ds3_response,
        "original_facts": original_facts,
        "confirmed_fact_ids": review_scope[
            "confirmed_fact_ids"
        ],
        "confirm_document_link": review_scope[
            "confirm_document_link"
        ],
    }

    # Require a positive decision from the trusted backend.
    trust = verify_review_trust(
        integrity_inputs=integrity_inputs,
        verifier=verifier,
    )

    provenance_index = {
        item["fact"]["fact_id"]: item["provenance"]
        for item in original_context["documentary_facts"]
    }

    documentary_facts = []

    for item in review["validated_facts"]:

        fact_id = item["reviewed_fact"]["fact_id"]

        documentary_facts.append({
            "original_fact": deepcopy(
                item["original_fact"]
            ),
            "reviewed_fact": deepcopy(
                item["reviewed_fact"]
            ),
            "assessment": deepcopy(
                item["assessment"]
            ),
            "provenance": deepcopy(
                provenance_index[fact_id]
            ),
        })

    # Preserve all original facts internally, including unselected ones.
    return {
        "context_version": "ds4_ds3_reviewed_context.v1",
        "case_id": case_id,
        "request_id": request_id,
        "document_id": document_id,
        "subject_id": subject_id,
        "evidence_id": evidence_id,
        "association_status": "human_review_verified",
        "assessment_status": "pending_authenticity_verification",
        "original_context": deepcopy(original_context),
        "review_scope": deepcopy(review_scope),
        "trust_context": deepcopy(trust),
        "original_fact_count": review["original_fact_count"],
        "confirmed_fact_count": review["confirmed_fact_count"],
        "unselected_fact_ids": deepcopy(
            review["unselected_fact_ids"]
        ),
        "documentary_facts": documentary_facts,
        "confirmation_origin": "trusted_backend_verifier",
        "reviewer_authenticated": True,
        "reviewer_authorized": True,
        "user_confirmed": True,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
