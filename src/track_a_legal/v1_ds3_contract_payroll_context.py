"""Internal contract and payslip context without legal inference."""

from copy import deepcopy
from decimal import Decimal, InvalidOperation

from src.track_a_legal.v1_ds3_contract_context import (
    build_contract_document_context,
)
from src.track_a_legal.tools.ds3_v2_contract_validation import (
    validate_ds3_live_response,
)


def build_contract_payroll_context(
    *,
    contract_response,
    payslip_response,
    case_id,
    subject_id,
    contract_evidence_id,
    payslip_evidence_id,
):
    """Preserve distinct documentary observations."""

    contract = build_contract_document_context(
        response=contract_response,
        case_id=case_id,
        subject_id=subject_id,
        evidence_id=contract_evidence_id,
    )

    validate_ds3_live_response(
        payslip_response,
        expected_case_id=case_id,
    )

    if payslip_response["operation"] != "analyze_document":
        raise ValueError("Document analysis required.")

    if payslip_response["result"]["document_type"] != "fiche_de_paie":
        raise ValueError("Payslip required.")

    if contract["document_id"] == payslip_response["document_id"]:
        raise ValueError("Distinct documents required.")

    if contract_response["card_id"] != payslip_response["card_id"]:
        raise ValueError("Document card mismatch.")

    if (
        not isinstance(payslip_evidence_id, str)
        or not payslip_evidence_id.strip()
        or contract_evidence_id == payslip_evidence_id
    ):
        raise ValueError("Distinct evidence identifiers required.")

    def observation(response, name, evidence_id, role):
        fields = response["result"]["fields"]
        citations = {}

        for citation in response["citations"]:
            identifier = citation["citation_id"]

            if identifier in citations:
                raise ValueError("Duplicate citation.")

            if citation["document_id"] != response["document_id"]:
                raise ValueError("Foreign citation.")

            citations[identifier] = citation

        field = fields.get(name)

        if field is not None:
            identifier = field.get("citation_id")

            if identifier is not None and identifier not in citations:
                raise ValueError("Unknown citation.")

        return {
            "semantic_role": role,
            "document_id": response["document_id"],
            "evidence_id": evidence_id,
            "original_field": deepcopy(field),
            "original_citation": deepcopy(
                citations.get(field.get("citation_id"))
                if field else None
            ),
            "user_confirmed": False,
        }

    contractual = observation(
        contract_response,
        "base_salary",
        contract_evidence_id,
        "contractual_base_salary",
    )

    printed = observation(
        payslip_response,
        "base_salary",
        payslip_evidence_id,
        "printed_base_salary",
    )

    contractual_hours = observation(
        contract_response,
        "work_hours_regime",
        contract_evidence_id,
        "contractual_work_hours_regime",
    )

    printed_hours = observation(
        payslip_response,
        "work_hours_regime",
        payslip_evidence_id,
        "printed_work_hours_regime",
    )

    contractual_unit = observation(
        contract_response,
        "salary_unit",
        contract_evidence_id,
        "contractual_salary_unit",
    )

    printed_mode = observation(
        payslip_response,
        "pay_mode",
        payslip_evidence_id,
        "printed_pay_mode",
    )

    def usable_monthly_unit(item):
        """Require a cited and reliable monthly salary unit."""
        from src.track_a_legal.v1_document_fact_validation import (
            classify_document_confidence,
        )

        field = item["original_field"]
        citation = item["original_citation"]

        if not field or not citation:
            return False

        return (
            field.get("value") == "mensuel"
            and field.get("value_type") == "enum"
            and field.get("unreadable_reason") is None
            and classify_document_confidence(
                field.get("confidence")
            ) == "ACCEPTABLE_CONFIDENCE"
        )

    def usable_salary_amount(item):
        """Require a cited and reliable monetary observation."""
        from src.track_a_legal.v1_document_fact_validation import (
            classify_document_confidence,
        )

        field = item["original_field"]

        if not field or not item["original_citation"]:
            return False

        return (
            field.get("value_type") == "montant"
            and field.get("unreadable_reason") is None
            and classify_document_confidence(
                field.get("confidence")
            ) == "ACCEPTABLE_CONFIDENCE"
        )

    def usable_hours(item):
        from src.track_a_legal.v1_document_fact_validation import (
            classify_document_confidence,
        )

        field = item["original_field"]
        citation = item["original_citation"]

        if not field or not citation:
            return None

        value = field.get("value")

        if (
            field.get("value_type") != "entier"
            or not isinstance(value, str)
            or not value.isascii()
            or not value.isdecimal()
            or len(value) > 9
            or int(value) <= 0
            or classify_document_confidence(
                field.get("confidence")
            ) != "ACCEPTABLE_CONFIDENCE"
        ):
            return None

        return int(value)

    contract_hours = usable_hours(contractual_hours)
    payslip_hours = usable_hours(printed_hours)

    hours_differ = (
        contract_hours != payslip_hours
        if contract_hours is not None
        and payslip_hours is not None
        else None
    )

    # A difference in amounts is not a legal contradiction.
    difference_observed = None

    left = contractual["original_field"]
    right = printed["original_field"]

    if (
        left and right
        and usable_monthly_unit(contractual_unit)
        and usable_monthly_unit(printed_mode)
        and usable_salary_amount(contractual)
        and usable_salary_amount(printed)
    ):
        currency = left.get("currency")

        if currency and currency == right.get("currency"):
            try:
                a = Decimal(str(left["value"]))
                b = Decimal(str(right["value"]))

                if a.is_finite() and b.is_finite():
                    difference_observed = a != b

            except (InvalidOperation, TypeError, ValueError):
                pass

    return {
        "context_version": "ds4_contract_payroll.internal.v1",
        "case_id": case_id,
        "subject_id": subject_id,
        "document_count": 2,
        "contract_context": contract,
        "original_payslip_response": deepcopy(payslip_response),
        "contractual_salary": contractual,
        "printed_salary": printed,
        "contractual_salary_unit": contractual_unit,
        "printed_pay_mode": printed_mode,
        "contractual_work_hours": contractual_hours,
        "printed_work_hours": printed_hours,
        "observed_work_hours_differ": hours_differ,
        "work_hours_comparability_status": "not_established",
        "observed_amounts_differ": difference_observed,
        "comparability_status": "not_established",
        "association_status": "caller_declared",
        "legal_contradiction_established": False,
        "payroll_period_inferred": False,
        "eligible_for_payroll_calculation": False,
        "unit_conversion_performed": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
        "salary_claim": None,
    }
