"""Conservative Track B report integration for DS4."""

from copy import deepcopy

from .v1_ds5_contract import validate_ds5_exchange


def adapt_ds5_report(request, response):
    """Preserve DS5 results without asserting legal applicability."""

    validate_ds5_exchange(request, response)

    params = request["params"]

    # Keep declared origins separate from verified information.
    professional_context = {}

    for field in (
        "secteur",
        "population",
        "categorie",
        "sous_categorie",
        "anciennete_annees",
        "degre",
        "date",
        "regime_heures",
        "mode_paie",
    ):
        value = params.get(field)

        professional_context[field] = {
            "value": deepcopy(value),
            "declared_origin": params.get("origines", {}).get(field),
            "confirmation_status": (
                "unknown" if value is None else "unconfirmed"
            ),
        }

    # Preserve the original exchange and prevent legal conclusions.
    result = {
        "contract_version": request["contract_version"],
        "request_id": request["request_id"],
        "operation": request["operation"],
        "ds5_status": response["status"],
        "computed_by": response["computed_by"],
        "professional_context": professional_context,
        "assessment_status": "pending_verification",
        "legal_conclusion": None,
        "salary_debt": None,
        "legal_applicability_confirmed": False,
        "lawyer_validated": False,
        "original_request": deepcopy(request),
        "original_response": deepcopy(response),
        "line_assessments": [],
    }

    # Refusals and technical errors cannot produce salary conclusions.
    if response["status"] != "ok":
        result["assessment_status"] = "insufficient_evidence"
        return result

    # Preserve every original DS5 line and its limitations.
    for line in response["rapport"]["lignes"]:
        result["line_assessments"].append({
            "rubrique": line["rubrique"],
            "code": line["code"],
            "ds5_status": line["statut"],
            "assessment_status": "pending_verification",
            "eligible_for_legal_conclusion": False,
            "difference_is_salary_debt": False,
            "original_line": deepcopy(line),
        })

    return result
