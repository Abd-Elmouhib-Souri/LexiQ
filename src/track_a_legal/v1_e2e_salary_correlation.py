"""Explicit DS3/DS5 business correlation for strict DS4 E2E."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds3_legal_context import (
    _require_identifier,
    _index_unique,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)

from src.track_a_legal.v1_ds5_legal_context import (
    build_ds5_legal_context,
)


def _unique_identifiers(values, label):
    """Validate a collection of unique nonblank identifiers."""

    if not isinstance(values, list):
        raise ValueError(f"Invalid {label}.")

    identifiers = [
        _require_identifier(value, label)
        for value in values
    ]

    if len(identifiers) != len(set(identifiers)):
        raise ValueError(f"Duplicate {label}.")

    return identifiers


def validate_salary_correlation(
    *,
    request: dict[str, Any],
    ds3_documents: list[dict[str, Any]],
    ds5_exchanges: list[dict[str, Any]],
    correlation_manifest: dict[str, Any],
) -> dict[str, Any]:
    """Validate explicit salary associations without inferring identity.

    Structural consistency is not proof of a real employee association.
    Backend authentication must be performed separately.
    """

    # Validate input collections before processing.
    if not isinstance(request, dict):
        raise ValueError("Invalid correlation request.")

    if not isinstance(ds3_documents, list):
        raise ValueError("Invalid correlation documents.")

    if not isinstance(ds5_exchanges, list):
        raise ValueError("Invalid correlation salary exchanges.")

    if not isinstance(correlation_manifest, dict):
        raise ValueError("Invalid salary correlation manifest.")

    request = deepcopy(request)
    documents = deepcopy(ds3_documents)
    exchanges = deepcopy(ds5_exchanges)
    manifest = deepcopy(correlation_manifest)

    case_id = _require_identifier(
        request.get("case_id"),
        "case_id",
    )

    request_id = _require_identifier(
        request.get("request_id"),
        "request_id",
    )

    # Require an explicit versioned correlation contract.
    expected_keys = {
        "correlation_version",
        "case_id",
        "request_id",
        "associations",
    }

    if set(manifest) != expected_keys:
        raise ValueError(
            "Invalid salary correlation manifest fields."
        )

    if manifest["correlation_version"] != (
        "ds4_salary_correlation.v1"
    ):
        raise ValueError(
            "Unsupported salary correlation version."
        )

    if manifest["case_id"] != case_id:
        raise ValueError("Correlation case_id mismatch.")

    if manifest["request_id"] != request_id:
        raise ValueError("Correlation request_id mismatch.")

    # Index the actual parties belonging to the DS4 case.
    parties = _index_unique(
        request.get("parties", []),
        "party_id",
        "correlation parties",
    )

    # Reuse existing DS5 validation before any association.
    salary_context = build_ds5_legal_context(
        case_id,
        exchanges,
    )

    salary_index = {}

    for assessment in salary_context["salary_assessments"]:

        salary_request_id = _require_identifier(
            assessment["original_request"].get("request_id"),
            "salary request_id",
        )

        if salary_request_id in salary_index:
            raise ValueError(
                "Duplicate salary correlation request."
            )

        salary_index[salary_request_id] = assessment

    # Index DS3 documents and their declared subjects.
    document_index = {}

    for document in documents:

        if not isinstance(document, dict):
            raise ValueError(
                "Invalid correlation document."
            )

        response = document.get("response")

        if not isinstance(response, dict):
            raise ValueError(
                "Invalid correlation document response."
            )

        if response.get("case_id") != case_id:
            raise ValueError(
                "Correlation document case mismatch."
            )

        document_id = _require_identifier(
            response.get("document_id"),
            "document_id",
        )

        subject_id = _require_identifier(
            document.get("subject_id"),
            "subject_id",
        )

        if subject_id not in parties:
            raise ValueError(
                "Unknown correlation document subject."
            )

        if document_id in document_index:
            raise ValueError(
                "Duplicate correlation document."
            )

        document_index[document_id] = {
            "subject_id": subject_id,
            "document_sha256": canonical_fingerprint(
                document
            ),
        }

    # Require complete and unique salary association coverage.
    associations = _index_unique(
        manifest["associations"],
        "ds5_request_id",
        "salary associations",
    )

    if set(associations) != set(salary_index):
        raise ValueError(
            "Salary correlation coverage mismatch."
        )

    validated = []

    linked_count = 0
    simulation_count = 0

    for salary_request_id in sorted(associations):

        association = associations[salary_request_id]

        if set(association) != {
            "ds5_request_id",
            "association_mode",
            "subject_id",
            "document_ids",
        }:
            raise ValueError(
                "Invalid salary association fields."
            )

        mode = association["association_mode"]

        subject_id = association["subject_id"]

        document_ids = _unique_identifiers(
            association["document_ids"],
            "associated document_id",
        )

        if mode == "independent_simulation":

            # A simulation must not be silently attributed.
            if subject_id is not None or document_ids:
                raise ValueError(
                    "Independent simulation cannot identify "
                    "a subject or associated documents."
                )

            simulation_count += 1

        elif mode == "document_linked":

            subject_id = _require_identifier(
                subject_id,
                "associated subject_id",
            )

            if subject_id not in parties:
                raise ValueError(
                    "Unknown salary association subject."
                )

            if not document_ids:
                raise ValueError(
                    "Document-linked salary requires documents."
                )

            for document_id in document_ids:

                if document_id not in document_index:
                    raise ValueError(
                        "Unknown associated document."
                    )

                if (
                    document_index[document_id]["subject_id"]
                    != subject_id
                ):
                    raise ValueError(
                        "Cross-subject salary association rejected."
                    )

            linked_count += 1

        else:
            raise ValueError(
                "Unsupported salary association mode."
            )

        assessment = salary_index[salary_request_id]

        # Bind associations to the original DS5 exchange.
        exchange_fingerprint = canonical_fingerprint({
            "request": assessment["original_request"],
            "response": assessment["original_response"],
        })

        # Keep only identifiers and integrity fingerprints.
        validated.append({
            "ds5_request_id": salary_request_id,
            "association_mode": mode,
            "subject_id": subject_id,
            "document_ids": sorted(document_ids),
            "ds5_exchange_sha256": exchange_fingerprint,
            "document_bindings": [
                {
                    "document_id": document_id,
                    "document_sha256": document_index[
                        document_id
                    ]["document_sha256"],
                }
                for document_id in sorted(document_ids)
            ],
            "association_status": "caller_declared",
            "association_authenticated": False,
            "salary_debt": None,
            "legal_conclusion": None,
        })

    # Preserve all limitations and prohibit automatic conclusions.
    return {
        "validation_version": (
            "ds4_salary_correlation_validation.v1"
        ),
        "case_id": case_id,
        "request_id": request_id,
        "correlation_consistency_validated": True,
        "salary_exchange_count": len(salary_index),
        "document_linked_count": linked_count,
        "independent_simulation_count": simulation_count,
        "associations": validated,
        "association_origin": "caller_declared",
        "association_authenticated": False,
        "salary_amount_comparison_performed": False,
        "temporal_business_consistency_verified": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "salary_debt": None,
        "legal_conclusion": None,
    }
