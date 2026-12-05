"""Internal contractual context, without payroll inference."""

from copy import deepcopy

from src.track_a_legal.tools.ds3_v2_contract_validation import (
    validate_ds3_live_response,
)

CONTRACT_FIELDS = (
    "employee_name",
    "employer_name",
    "contract_type",
    "start_date",
    "end_date",
    "signature_date",
    "trial_period",
    "job_qualification",
    "category",
    "grade",
    "base_salary",
    "salary_unit",
    "work_hours_regime",
    "collective_agreement",
    "sector",
)


def build_contract_document_context(
    *,
    response,
    case_id,
    subject_id,
    evidence_id,
):
    """Preserve contractual observations for internal review."""

    for identifier in (case_id, subject_id, evidence_id):
        if not isinstance(identifier, str) or not identifier.strip():
            raise ValueError("Invalid contract context identifier.")

    # Require the original response to belong to this case.
    validate_ds3_live_response(
        response,
        expected_case_id=case_id,
    )

    if response["operation"] != "analyze_document":
        raise ValueError("Document analysis required.")

    original = deepcopy(response)
    result = original["result"]

    if result["document_type"] != "contrat_travail":
        raise ValueError("Employment contract required.")

    document_id = original["document_id"]
    citations = {}

    # Reject duplicate and foreign citations.
    for citation in original["citations"]:
        identifier = citation["citation_id"]

        if identifier in citations:
            raise ValueError("Duplicate contract citation.")

        if citation["document_id"] != document_id:
            raise ValueError("Foreign contract citation.")

        citations[identifier] = citation

    observations = []

    # Preserve each field independently, including missing values.
    for name in CONTRACT_FIELDS:
        field = result["fields"].get(name)

        if field is None:
            continue

        citation_id = field.get("citation_id")

        if citation_id is not None and citation_id not in citations:
            raise ValueError("Unknown contract citation.")

        observations.append({
            "field_name": name,
            "semantic_role": (
                "contractual_base_salary"
                if name == "base_salary"
                else name
            ),
            "original_field": deepcopy(field),
            "original_citation": deepcopy(
                citations.get(citation_id)
            ),
            "user_confirmed": False,
        })

    return {
        "context_version": "ds4_contract_context.internal.v1",
        "case_id": case_id,
        "subject_id": subject_id,
        "evidence_id": evidence_id,
        "document_id": document_id,
        "document_type": "contrat_travail",
        "original_response": original,
        "observations": observations,
        "payroll_period": None,
        "association_status": "caller_declared",
        "assessment_status": "pending_verification",
        "eligible_for_payroll_calculation": False,
        "unit_conversion_performed": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
        "salary_claim": None,
    }
