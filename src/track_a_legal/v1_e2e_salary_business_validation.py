"""Temporal and professional assessment of DS3/DS5 associations."""

from copy import deepcopy
from datetime import date
from typing import Any

from src.track_a_legal.v1_e2e_salary_correlation import (
    validate_salary_correlation,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)

from src.track_a_legal.tools.ds3_document_provenance import (
    build_document_provenance,
)

from src.track_a_legal.tools.ds3_v2_contract_validation import (
    validate_ds3_live_response,
)


PROFESSIONAL_FIELDS = (
    "secteur",
    "population",
    "categorie",
    "sous_categorie",
    "anciennete_annees",
    "degre",
    "regime_heures",
    "mode_paie",
)


def _parse_date(value):
    """Parse an explicit ISO date without guessing missing values."""

    if value is None:
        return None, "missing"

    if not isinstance(value, str):
        return None, "invalid"

    try:
        parsed = date.fromisoformat(value)

    except ValueError:
        return None, "invalid"

    if parsed.isoformat() != value:
        return None, "invalid"

    return parsed, "available"


def _assess_document_period(document, calculation_date):
    """Compare the calculation date with documented period fields."""

    response = document["response"]

    document_id = response["document_id"]

    provenance = build_document_provenance(
        response,
        document["subject_id"],
    )

    periods = set()

    # Read the original period fields, not inferred salary values.
    for item in provenance.values():

        start = item["period_start_source"]["field"].get(
            "value"
        )

        end = item["period_end_source"]["field"].get(
            "value"
        )

        parsed_start, start_status = _parse_date(start)

        parsed_end, end_status = _parse_date(end)

        if (
            start_status != "available"
            or end_status != "available"
        ):
            return {
                "document_id": document_id,
                "period_start": None,
                "period_end": None,
                "temporal_status": "not_verifiable",
                "reason": "DOCUMENT_PERIOD_UNAVAILABLE_OR_INVALID",
            }

        periods.add((parsed_start, parsed_end))

    # Never invent a period when documentary extraction is absent.
    if not periods:

        return {
            "document_id": document_id,
            "period_start": None,
            "period_end": None,
            "temporal_status": "not_verifiable",
            "reason": "DOCUMENT_PERIOD_UNAVAILABLE",
        }

    if len(periods) != 1:

        return {
            "document_id": document_id,
            "period_start": None,
            "period_end": None,
            "temporal_status": "not_verifiable",
            "reason": "CONFLICTING_DOCUMENT_PERIODS",
        }

    start, end = next(iter(periods))

    result = {
        "document_id": document_id,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "temporal_status": "not_verifiable",
        "reason": None,
    }

    if start > end:

        result["reason"] = "INVALID_DOCUMENT_PERIOD_ORDER"

    elif calculation_date is None:

        result["reason"] = "CALCULATION_DATE_UNAVAILABLE"

    elif start <= calculation_date <= end:

        result["temporal_status"] = "within_document_period"

    else:

        result["temporal_status"] = "outside_document_period"

        result["reason"] = (
            "CALCULATION_DATE_OUTSIDE_DOCUMENT_PERIOD"
        )

    return result


def assess_salary_business_consistency(
    *,
    request: dict[str, Any],
    ds3_documents: list[dict[str, Any]],
    ds5_exchanges: list[dict[str, Any]],
    correlation_manifest: dict[str, Any],
) -> dict[str, Any]:
    """Assess observable business consistency without legal inference.

    Role labels and professional parameters remain declared information.
    Period comparison does not establish legal applicability.
    """

    # Isolate all original sources.
    request = deepcopy(request)
    documents = deepcopy(ds3_documents)
    exchanges = deepcopy(ds5_exchanges)
    manifest = deepcopy(correlation_manifest)

    snapshot = {
        "request": request,
        "ds3_documents": documents,
        "ds5_exchanges": exchanges,
        "correlation_manifest": manifest,
    }

    source_fingerprint = canonical_fingerprint(snapshot)

    # Reuse the qualified structural correlation validator.
    correlation = validate_salary_correlation(
        request=request,
        ds3_documents=documents,
        ds5_exchanges=exchanges,
        correlation_manifest=manifest,
    )

    parties = {
        party["party_id"]: party
        for party in request["parties"]
    }

    document_index = {
        document["response"]["document_id"]: document
        for document in documents
    }

    exchange_index = {
        exchange["request"]["request_id"]: exchange
        for exchange in exchanges
    }

    assessments = []

    # Assess each salary exchange without merging hypotheses.
    for association in correlation["associations"]:

        exchange_id = association["ds5_request_id"]

        exchange = exchange_index[exchange_id]

        params = exchange["request"]["params"]

        declared_origins = params.get("origines") or {}

        if not isinstance(declared_origins, dict):
            raise ValueError(
                "Invalid professional origins."
            )

        calculation_date, date_status = _parse_date(
            params.get("date")
        )

        professional_fields = {}

        for field in PROFESSIONAL_FIELDS:

            value = params.get(field)

            professional_fields[field] = {
                "value": deepcopy(value),
                "declared_origin": deepcopy(
                    declared_origins.get(field)
                ),
                "availability": (
                    "missing"
                    if value is None
                    or (
                        isinstance(value, str)
                        and not value.strip()
                    )
                    else "declared"
                ),
                "independently_verified": False,
            }

        subject_id = association["subject_id"]

        role = None
        document_assessments = []

        if association["association_mode"] == (
            "document_linked"
        ):

            # The shared DS4 schema uses unrestricted role labels.
            # Preserve the role without inventing an employee ontology.
            role = parties[subject_id].get("role")

            for document_id in association["document_ids"]:

                document = document_index[document_id]

                # Reject unusable or incorrectly scoped DS3 responses.
                validate_ds3_live_response(
                    document["response"],
                    expected_case_id=request["case_id"],
                )

                document_assessments.append(
                    _assess_document_period(
                        document,
                        calculation_date,
                    )
                )

            statuses = {
                item["temporal_status"]
                for item in document_assessments
            }

            if "outside_document_period" in statuses:

                temporal_status = (
                    "outside_at_least_one_document_period"
                )

            elif statuses == {"within_document_period"}:

                temporal_status = "within_all_document_periods"

            else:

                temporal_status = "not_verifiable"

        else:

            temporal_status = "not_applicable"

        assessments.append({
            "ds5_request_id": exchange_id,
            "association_mode": association["association_mode"],
            "subject_id": subject_id,
            "declared_party_role": deepcopy(role),
            "employee_role_verified": False,
            "ds5_response_status": exchange["response"]["status"],
            "calculation_date": (
                calculation_date.isoformat()
                if calculation_date is not None
                else None
            ),
            "calculation_date_status": date_status,
            "temporal_status": temporal_status,
            "document_period_assessments": document_assessments,
            "professional_fields": professional_fields,
            "professional_consistency_verified": False,
            "legal_applicability_verified": False,
            "salary_amount_comparison_performed": False,
            "salary_debt": None,
            "legal_conclusion": None,
        })

    # Detect unexpected mutations during assessment.
    if canonical_fingerprint(snapshot) != source_fingerprint:

        raise ValueError(
            "Salary business assessment source mutation."
        )

    return {
        "assessment_version": (
            "ds4_salary_business_assessment.v1"
        ),
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "structural_correlation_validated": True,
        "business_assessment_performed": True,
        "salary_exchange_count": len(assessments),
        "assessments": assessments,
        "association_authenticated": False,
        "employee_role_verified": False,
        "professional_consistency_verified": False,
        "temporal_business_consistency_verified": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "salary_debt": None,
        "legal_conclusion": None,
    }
