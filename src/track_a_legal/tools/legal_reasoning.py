"""Legal Reasoning Engine - Lawyer Track DS4.

Version initiale : preparation securisee du raisonnement.
Aucune conclusion juridique n'est produite automatiquement.
"""

from typing import Any

from src.track_a_legal.tools.ds2_to_ds4_adapter import adapt_ds2_to_ds4

from src.track_a_legal.v1_ds2_adapter import validate_ds2_response
from src.track_a_legal.tools.legal_source_validation import (
    is_usable_legal_response,
)


def prepare_legal_reasoning(
    case_analysis: dict,
    legal_response: Any,
) -> dict:
    """
    Preparer le raisonnement juridique sans inventer de conclusion.

    Args:
        case_analysis: analyse structuree du dossier DS4.
        legal_response: reponse de recherche juridique DS2.

    Returns:
        Decision interne d'abstention ou de poursuite des controles.

    Important :
        Une validation structurelle DS2 ne prouve pas
        l'authenticite ni l'applicabilite des sources.
    """

    # V?rifier le contrat DS2 et la coh?rence temporelle.
    # Une incoh?rence bloque le raisonnement juridique.
    reference_date = (
        case_analysis.get("reference_date")
        if isinstance(case_analysis, dict)
        else None
    )

    try:
        adapted = adapt_ds2_to_ds4(
            legal_response,
            reference_date=reference_date,
        )

        # Require at least one source not explicitly excluded.
        candidates = [
            source
            for source in adapted["legal_temporal_sources"]
            if source.get("citable") is not False
            and source.get("doc_kind") != "pointeur"
        ]

        if not candidates:
            return {
                "status": "insufficient_sources",
                "legal_conclusion": None,
                "citation_ids": [],
                "reason": "legal_source_unavailable",
            }
    except ValueError:
        return {
            "status": "insufficient_sources",
            "legal_conclusion": None,
            "citation_ids": [],
            "reason": "legal_source_unavailable",
        }

    # Verifier l'identifiant du dossier avant de poursuivre.
    # Un identifiant absent, vide ou invalide bloque l'analyse.
    if (
        not isinstance(case_analysis, dict)
        or not isinstance(case_analysis.get("case_id"), str)
        or not case_analysis["case_id"].strip()
    ):
        return {
            "status": "invalid_case",
            "legal_conclusion": None,
            "citation_ids": [],
            "reason": "missing_case_id",
        }

    # Verifier que claims_analysis est une liste.
    # Refuser les valeurs absentes ou de type incorrect.
    if not isinstance(case_analysis.get("claims_analysis"), list):
        return {
            "status": "invalid_case",
            "legal_conclusion": None,
            "citation_ids": [],
            "reason": "invalid_claims_analysis",
        }
    # Les sources ont passe les controles preliminaires.
    # Les controles de pertinence et d'applicabilite restent
    # necessaires avant tout raisonnement juridique.
    return {
        "status": "pending_verification",
        "legal_conclusion": None,
        "citation_ids": [],
        "reason": "additional_legal_verification_required",
    }
