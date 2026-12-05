"""Internal DS5 salary context for preliminary DS4 deliverables."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds5_adapter import adapt_ds5_report


def build_ds5_legal_context(
    case_id: str,
    exchanges: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build a case-bound salary context without legal conclusions."""

    # Require an explicit and valid case identifier.
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError("Invalid DS4 case identifier.")

    if not isinstance(exchanges, list):
        raise ValueError("Invalid DS5 exchanges.")

    assessments = []
    seen_request_ids = set()

    for exchange in exchanges:

        # Reject malformed or ambiguous exchange structures.
        if not isinstance(exchange, dict):
            raise ValueError("Invalid DS5 exchange.")

        if set(exchange) != {"case_id", "request", "response"}:
            raise ValueError("Invalid DS5 exchange structure.")

        # Prevent accidental mixing of different case identifiers.
        if exchange["case_id"] != case_id:
            raise ValueError("DS5 case_id mismatch.")

        # Revalidate each original DS5 exchange.
        adapted = adapt_ds5_report(
            exchange["request"],
            exchange["response"],
        )

        request_id = adapted["request_id"]

        # Prevent duplicate salary assessments.
        if request_id in seen_request_ids:
            raise ValueError("Duplicate DS5 request identifier.")

        seen_request_ids.add(request_id)

        # Preserve each independent professional hypothesis.
        assessments.append(deepcopy(adapted))

    # Keep salary assessments separate from legal findings.
    return {
        "context_version": "ds4_ds5_legal_context.v1",
        "case_id": case_id,
        "association_status": "caller_declared",
        "assessment_status": (
            "pending_verification"
            if assessments
            else "not_provided"
        ),
        "salary_assessments": assessments,
        "legal_conclusion": None,
        "salary_debt": None,
        "legal_applicability_confirmed": False,
        "lawyer_validated": False,
    }
