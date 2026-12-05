"""Mandatory business-source preflight for strict DS4 E2E."""

from copy import deepcopy
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from src.track_a_legal.v1_case_analysis import SCHEMA

from src.track_a_legal.v1_document_fact_validation import (
    assess_document_fact,
)

from src.track_a_legal.v1_ds3_mixed_document_context import (
    build_ds3_mixed_document_context,
)

from src.track_a_legal.v1_ds3_review_trust import (
    ReviewTrustVerifier,
)

from src.track_a_legal.v1_ds5_legal_context import (
    build_ds5_legal_context,
)

from src.track_a_legal.v1_ds3_legal_context import (
    _require_identifier,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


_REQUEST_VALIDATOR = Draft202012Validator(
    SCHEMA,
    format_checker=FormatChecker(),
)


class E2EPreflightError(ValueError):
    """Reject invalid business sources before legal analysis."""



from src.track_a_legal.v1_ds3_mixed_document_projection import (
    _project_validated_context,
)


def validate_e2e_preflight(
    *,
    request: dict[str, Any],
    ds3_documents: list[dict[str, Any]],
    ds5_exchanges: list[dict[str, Any]],
    review_verifier: ReviewTrustVerifier | None = None,
) -> dict[str, Any]:
    """Validate business sources without executing legal analysis.

    This internal gate does not establish document authenticity,
    legal applicability or salary debt.
    """

    # Validate entry types.
    if not isinstance(request, dict):
        raise E2EPreflightError("Invalid DS4 request.")

    if not isinstance(ds3_documents, list):
        raise E2EPreflightError("Invalid DS3 collection.")

    if not isinstance(ds5_exchanges, list):
        raise E2EPreflightError("Invalid DS5 collection.")

    if (
        review_verifier is not None
        and not callable(review_verifier)
    ):
        raise E2EPreflightError("Invalid review verifier.")

    # Work exclusively on isolated snapshots.
    request = deepcopy(request)
    documents = deepcopy(ds3_documents)
    exchanges = deepcopy(ds5_exchanges)

    snapshot = {
        "request": request,
        "ds3_documents": documents,
        "ds5_exchanges": exchanges,
    }

    source_fingerprint = canonical_fingerprint(snapshot)

    # Validate the official DS4 request before consuming sources.
    if not _REQUEST_VALIDATOR.is_valid(request):
        raise E2EPreflightError(
            "Invalid DS4 preflight request contract."
        )

    case_id = _require_identifier(
        request.get("case_id"),
        "DS4 case_id",
    )

    request_id = _require_identifier(
        request.get("request_id"),
        "DS4 request_id",
    )

    facts = request.get("document_facts", [])

    if not isinstance(facts, list):
        raise E2EPreflightError(
            "Invalid preflight documentary facts."
        )

    # Build only deterministic documentary assessments.
    # Do not execute analyze_case_v1 or legal reasoning.
    assessments = [
        assess_document_fact(deepcopy(fact))
        for fact in facts
    ]

    preliminary_assessment = {
        "case_id": case_id,
        "document_fact_assessments": assessments,
    }

    # Validate DS5 contracts and salary hypotheses before analysis.
    salary_context = build_ds5_legal_context(
        case_id,
        exchanges,
    )

    # Validate documentary provenance and trusted human reviews.
    documentary_context = build_ds3_mixed_document_context(
        request=request,
        analysis=preliminary_assessment,
        documents=documents,
        verifier=review_verifier,
    )

    # Verify scope and collection coverage.
    if salary_context.get("case_id") != case_id:
        raise E2EPreflightError(
            "Preflight salary case mismatch."
        )

    if documentary_context.get("case_id") != case_id:
        raise E2EPreflightError(
            "Preflight documentary case mismatch."
        )

    if documentary_context.get("request_id") != request_id:
        raise E2EPreflightError(
            "Preflight documentary request mismatch."
        )

    if documentary_context.get("document_count") != len(documents):
        raise E2EPreflightError(
            "Preflight documentary coverage mismatch."
        )

    if len(
        salary_context["salary_assessments"]
    ) != len(exchanges):
        raise E2EPreflightError(
            "Preflight salary coverage mismatch."
        )

    # Detect unexpected source mutation.
    if canonical_fingerprint(snapshot) != source_fingerprint:
        raise E2EPreflightError(
            "Preflight source mutation detected."
        )

    # Preserve internal validation fingerprints for later comparison.
    return {
        "preflight_version": "ds4_e2e_preflight.v1",
        "case_id": case_id,
        "request_id": request_id,
        "preflight_validated": True,
        "source_fingerprint": source_fingerprint,
        "documentary_projection_sha256": canonical_fingerprint(
            _project_validated_context(documentary_context)
        ),
        "documentary_context_sha256": canonical_fingerprint(
            documentary_context
        ),
        "salary_context_sha256": canonical_fingerprint(
            salary_context
        ),
        "documentary_assessments_sha256": canonical_fingerprint(
            assessments
        ),
        "ds3_document_count": len(documents),
        "ds5_exchange_count": len(exchanges),
        "documentary_fact_count": len(facts),
        "confirmed_fact_count": documentary_context[
            "confirmed_fact_count"
        ],
        "unconfirmed_fact_count": documentary_context[
            "unconfirmed_fact_count"
        ],
        "legal_analysis_executed": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
