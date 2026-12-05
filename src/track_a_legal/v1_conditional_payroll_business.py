"""Documentary consistency checks for conditional payroll scenarios."""

import math
import re

from collections import Counter
from copy import deepcopy
from datetime import date
from decimal import Decimal, ROUND_DOWN

from src.track_a_legal.tools.ds3_v2_contract_validation import (
    validate_ds3_live_response,
)


FIELD_MAPPING = {
    "period_start": "date",
    "category": "categorie",
    "grade": "degre",
    "sub_category": "sous_categorie",
    "work_hours_regime": "regime_heures",
    "pay_mode": "mode_paie",
    "base_salary": "salaire_base_imprime",
}


REQUIRED_DOCUMENTARY_PARAMETERS = {
    "date",
    "categorie",
    "degre",
    "regime_heures",
    "mode_paie",
    "salaire_base_imprime",
}


def _usable(field, citations, document_id, *, amount=False):
    """Check source readability without certifying authenticity."""

    if not isinstance(field, dict):
        return False

    value = field.get("value")
    confidence = field.get("confidence")

    if (
        value is None
        or field.get("unreadable_reason") is not None
        or type(confidence) not in (int, float)
        or not math.isfinite(confidence)
        or not 0.90 <= confidence <= 1
    ):
        return False

    if amount and (
        not isinstance(value, str)
        or re.fullmatch(r"[0-9]+\.[0-9]{3}", value) is None
    ):
        return False

    citation = citations.get(field.get("citation_id"), {})

    return (
        citation.get("document_id") == document_id
        and type(citation.get("page")) is int
        and citation["page"] >= 1
        and isinstance(citation.get("excerpt"), str)
        and bool(citation["excerpt"].strip())
    )


def _seniority(hire_date, reference_date):
    """Reproduce the DS1 documentary proposal, not a DS5 legal rule."""

    hired = date.fromisoformat(hire_date)
    reference = date.fromisoformat(reference_date)

    if hired > reference:
        raise ValueError("Invalid documentary seniority dates.")

    def anniversary(year):
        try:
            return hired.replace(year=year)
        except ValueError:
            return date(year, 2, 28)

    years = reference.year - hired.year
    previous = anniversary(reference.year)

    if previous > reference:
        years -= 1
        previous = anniversary(reference.year - 1)

    following = anniversary(previous.year + 1)

    fraction = (
        Decimal((reference - previous).days)
        / Decimal((following - previous).days)
    )

    return (Decimal(years) + fraction).quantize(
        Decimal("0.000001"),
        rounding=ROUND_DOWN,
    )


def assess_conditional_payroll_business(
    *,
    ds3_response,
    ds5_exchanges,
    conditional_context,
):
    """Assess observable consistency without producing legal conclusions."""

    response = deepcopy(ds3_response)
    exchanges = deepcopy(ds5_exchanges)
    context = deepcopy(conditional_context)

    validate_ds3_live_response(
        response,
        expected_case_id=context["case_id"],
    )

    document_id = response["document_id"]

    if document_id != context["document_id"]:
        raise ValueError("Conditional document mismatch.")

    fields = response["result"]["fields"]

    citations = {
        item["citation_id"]: item
        for item in response["citations"]
    }

    assessments = []

    for exchange in exchanges:
        params = exchange["request"]["params"]
        checks = []

        # Comparer les champs documentaires sans inventer de valeurs.
        for source, target in FIELD_MAPPING.items():
            field = fields.get(source) or {}
            supplied = params.get(target)
            expected = field.get("value")

            usable = _usable(
                field,
                citations,
                document_id,
                amount=source == "base_salary",
            )

            if source == "base_salary":
                usable = usable and field.get("currency") == "TND"

            if source == "work_hours_regime" and usable:
                if str(expected) in {"40", "42", "48"}:
                    expected = int(expected)
                else:
                    usable = False

            if supplied is None:
                status = (
                    "required_parameter_missing"
                    if target in REQUIRED_DOCUMENTARY_PARAMETERS
                    else "not_supplied"
                )
            elif not usable:
                status = "unsupported_documentary_value"
            elif supplied != expected:
                status = "mismatch"
            else:
                status = "matched"

            checks.append({
                "parameter": target,
                "status": status,
            })

        # Comparer la proposition documentaire d'anciennete.
        hire = fields.get("hire_date") or {}
        start = fields.get("period_start") or {}
        supplied = params.get("anciennete_annees")

        seniority_status = "not_supplied"

        if supplied is not None:
            if all(
                _usable(field, citations, document_id)
                for field in (hire, start)
            ):
                try:
                    expected = _seniority(
                        hire["value"],
                        start["value"],
                    )
                    seniority_status = (
                        "matched"
                        if Decimal(str(supplied)) == expected
                        else "mismatch"
                    )
                except (ValueError, ArithmeticError):
                    seniority_status = "not_verifiable"
            else:
                seniority_status = "not_verifiable"

        checks.append({
            "parameter": "anciennete_annees",
            "status": seniority_status,
        })

        # Verifier la coherence temporelle sans inventer de date.
        start = fields.get("period_start") or {}
        end = fields.get("period_end") or {}

        temporal_status = "not_verifiable"

        if all(
            _usable(field, citations, document_id)
            for field in (start, end)
        ):
            try:
                period_start = date.fromisoformat(start["value"])
                period_end = date.fromisoformat(end["value"])
                calculation_date = date.fromisoformat(params["date"])
                reference_date = date.fromisoformat(
                    context["case_reference_date"]
                )

                temporal_status = (
                    "matched"
                    if (
                        period_start
                        <= calculation_date
                        <= period_end
                        <= reference_date
                    )
                    else "mismatch"
                )

            except (KeyError, TypeError, ValueError):
                temporal_status = "not_verifiable"

        checks.append({
            "parameter": "documentary_period",
            "status": temporal_status,
        })

        # Comparer les montants des primes avec leur multiplicite.
        # Ne pas inferer les codes juridiques depuis les libelles.
        lines = response["result"].get("pay_lines", [])
        printed = params.get("primes_imprimees", [])

        usable_lines = all(
            _usable(
                {**line, "value": line.get("amount")},
                citations,
                document_id,
                amount=True,
            )
            for line in lines
        )

        if not usable_lines:
            prime_status = "not_verifiable"
        else:
            expected_amounts = Counter(
                line["amount"] for line in lines
            )

            supplied_amounts = Counter(
                prime.get("montant") for prime in printed
            )

            prime_status = (
                "matched"
                if expected_amounts == supplied_amounts
                else "mismatch"
            )

        checks.append({
            "parameter": "primes_imprimees",
            "status": prime_status,
        })

        blockers = [
            check["parameter"]
            for check in checks
            if check["status"] in {
                "mismatch",
                "unsupported_documentary_value",
                "required_parameter_missing",
                "not_verifiable",
            }
        ]

        assessments.append({
            "ds5_request_id": exchange["request"]["request_id"],
            "checks": checks,
            "blocking_parameters": blockers,
            "no_detected_documentary_conflict": not blockers,
            "prime_classification_verified": False,
        })

    return {
        "assessment_version":
            "ds4_conditional_payroll_business.v1",
        "case_id": context["case_id"],
        "document_id": document_id,
        "assessments": assessments,
        "no_detected_documentary_conflict": (
            bool(assessments)
            and all(
                item["no_detected_documentary_conflict"]
                for item in assessments
            )
        ),
        "human_confirmation_verified": False,
        "professional_consistency_verified": False,
        "official_authenticity_confirmed": False,
        "unit_conversion_performed": False,
        "lawyer_validated": False,
        "salary_debt": None,
        "legal_conclusion": None,
    }
