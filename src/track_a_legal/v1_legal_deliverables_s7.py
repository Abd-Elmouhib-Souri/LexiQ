"""S7: preliminary legal deliverables without automated legal conclusions."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_five_pillars import build_five_pillars

from src.track_a_legal.v1_ds3_document_projection import (
    build_ds3_document_projection,
)

from src.track_a_legal.v1_ds3_mixed_document_projection import (
    build_ds3_mixed_document_projection,
)
from src.track_a_legal.v1_ds3_review_trust import (
    ReviewTrustVerifier,
)

from src.track_a_legal.v1_document_review_details import (
    build_document_review_details,
)

from src.track_a_legal.v1_ds5_legal_context import (
    build_ds5_legal_context,
)


from src.track_a_legal.v1_conditional_payroll_context import (
    validate_conditional_payroll_context,
)

def generate_legal_deliverables_s7(
    analysis: dict[str, Any],
    *,
    document_review_request: dict[str, Any] | None = None,
    expected_ds3_context_sha256: str | None = None,
    ds5_exchanges: list[dict[str, Any]] | None = None,
    conditional_payroll_context: dict[str, Any] | None = None,
    ds3_request: dict[str, Any] | None = None,
    ds3_documents: list[dict[str, Any]] | None = None,
    ds3_mixed_documents: list[dict[str, Any]] | None = None,
    ds3_review_verifier: ReviewTrustVerifier | None = None,
) -> dict[str, Any]:
    """Build traceable preparatory deliverables from a validated analysis."""


    # An integrity reference is meaningful only in mixed mode.
    if (
        expected_ds3_context_sha256 is not None
        and ds3_mixed_documents is None
    ):
        raise ValueError(
            "Documentary integrity reference requires mixed documents."
        )


    if not isinstance(analysis, dict):
        raise ValueError("Invalid DS4 analysis.")

    # Require both documentary inputs when DS3 is supplied.
    # Reject simultaneous legacy and mixed documentary modes.
    if (
        ds3_documents is not None
        and ds3_mixed_documents is not None
    ):
        raise ValueError("Conflicting DS3 documentary modes.")

    has_documents = (
        ds3_documents is not None
        or ds3_mixed_documents is not None
    )

    if (ds3_request is not None) != has_documents:
        raise ValueError("Incomplete DS3 documentary inputs.")

    if (
        ds3_review_verifier is not None
        and ds3_mixed_documents is None
    ):
        raise ValueError("Unexpected DS3 review verifier.")

    # Detailed review must remain separate from minimized DS3 modes.
    if document_review_request is not None and has_documents:
        raise ValueError(
            "Detailed review cannot be combined with minimized DS3 modes."
        )

    # Reutiliser les cinq piliers existants sans modifier l'analyse.
    five_pillars = build_five_pillars(deepcopy(analysis))
    pillars = five_pillars["pillars"]

    # Conserver les donnees et les incertitudes sans inference nouvelle.
    sections = [
        {
            "section_id": "S7-01",
            "title": "Faits du dossier",
            "content": deepcopy(pillars["faits"]),
        },
        {
            "section_id": "S7-02",
            "title": "Declarations et demandes",
            "content": deepcopy(pillars["declarations"]),
        },
        {
            "section_id": "S7-03",
            "title": "Regles et sources juridiques",
            "content": deepcopy(pillars["regles"]),
        },
        {
            "section_id": "S7-04",
            "title": "Interpretation juridique",
            "content": deepcopy(pillars["interpretation"]),
        },
        {
            "section_id": "S7-05",
            "title": "Strategie juridique",
            "content": deepcopy(pillars["strategie"]),
        },
    ]

    # La validation par avocat reste obligatoire.
    document = {
        "deliverable_version": "track_a_legal_deliverables_s7.v1",
        "case_id": five_pillars["case_id"],
        "document_status": "preparatory",
        "lawyer_validated": False,
        "sections": sections,
        "legal_conclusion": None,
    }

    # Preserve backward compatibility when DS5 is absent.
    if ds5_exchanges is not None:
        document["ds5_salary_context"] = build_ds5_legal_context(
            document["case_id"],
            ds5_exchanges,
        )

    # Preserve conditional payroll annotations outside legal facts.
    if conditional_payroll_context is not None:
        if ds5_exchanges is None:
            raise ValueError("Conditional context requires DS5 exchanges.")

        document["conditional_payroll_context"] = (
            validate_conditional_payroll_context(
                case_id=document["case_id"],
                exchanges=ds5_exchanges,
                context=conditional_payroll_context,
            )
        )

    # Rebuild the documentary projection without exposing raw DS3 data.
    if ds3_request is not None and ds3_documents is not None:
        document["ds3_document_context"] = (
            build_ds3_document_projection(
                request=ds3_request,
                analysis=analysis,
                documents=ds3_documents,
            )
        )

    # Reconstruct the minimized P7 documentary projection.
    if ds3_mixed_documents is not None:

        document["ds3_document_context"] = (
            build_ds3_mixed_document_projection(
                expected_context_sha256=expected_ds3_context_sha256,
                request=ds3_request,
                analysis=analysis,
                documents=ds3_mixed_documents,
                verifier=ds3_review_verifier,
            )
        )

    # Explicit review only; caller authorization is external.
    if document_review_request is not None:
        document["document_review_details"] = (
            build_document_review_details(
                document_review_request,
                analysis,
            )
        )

    return document
