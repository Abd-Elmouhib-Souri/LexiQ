"""Strict DS3 v2 response validation at the DS4 boundary."""

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from src.track_a_legal.tools.document_source_validation import (
    is_usable_document_response,
)


# Load the official DS3 response schema.
SCHEMA_PATH = (
    Path(__file__).resolve().parents[3]
    / "data/mock_cards/schemas"
    / "document_intelligence_response.v2.schema.json"
)

SCHEMA = json.loads(
    SCHEMA_PATH.read_text(encoding="utf-8-sig")
)

Draft202012Validator.check_schema(SCHEMA)

VALIDATOR = Draft202012Validator(
    SCHEMA,
    format_checker=FormatChecker(),
)

# Map supported operations to their official result types.
OPERATION_RESULTS = {
    "analyze_document": "DocumentAnalysis",
    "extract_wage_grid": "WageGrid",
}

RESULT_VALIDATORS = {
    operation: VALIDATOR.evolve(
        schema={
            "$defs": SCHEMA["$defs"],
            "$ref": f"#/$defs/{result_type}",
        }
    )
    for operation, result_type in OPERATION_RESULTS.items()
}


def validate_ds3_v2_response(
    response: Any,
    *,
    expected_case_id: str | None = None,
) -> None:
    """Validate the official contract and response consistency."""

    # Reject malformed top-level structures.
    if not isinstance(response, dict):
        raise ValueError("Invalid DS3 response structure.")

    # Require an explicit contract version.
    if response.get("contract_version") != "ds3.v2":
        raise ValueError("Invalid DS3 contract version.")

    # Validate the entire official JSON Schema.
    error = next(VALIDATOR.iter_errors(response), None)

    if error is not None:
        location = ".".join(
            str(part) for part in error.absolute_path
        ) or "$"

        raise ValueError(
            f"Invalid DS3 schema field: {location}"
        )

    # Restrict processing to supported operations.
    operation = response["operation"]

    if operation not in OPERATION_RESULTS:
        raise ValueError("Unsupported DS3 operation.")

    # Check explicit case correlation when requested.
    if expected_case_id is not None:
        if (
            not isinstance(expected_case_id, str)
            or not expected_case_id.strip()
        ):
            raise ValueError("Invalid expected case identifier.")

        if response.get("case_id") != expected_case_id:
            raise ValueError("DS3 case_id mismatch.")

    # Check consistency between declared mode and producer.
    expected_producer = {
        "live": "document_intelligence.service",
        "mock": "document_intelligence.mock",
    }[response["mode"]]

    if response["computed_by"] != expected_producer:
        raise ValueError("Inconsistent DS3 producer and mode.")

    status = response["status"]
    result = response["result"]
    refusal = response["refus"]
    error = response.get("erreur")

    # Validate successful responses.
    if status == "ok":
        if result is None or refusal is not None or error is not None:
            raise ValueError("Inconsistent successful DS3 response.")

        for field in ("request_id", "card_id", "document_id"):
            value = response[field]

            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Invalid DS3 identifier: {field}")

        # Ensure the result matches the declared operation.
        if not RESULT_VALIDATORS[operation].is_valid(result):
            raise ValueError("DS3 operation/result mismatch.")

    # Preserve refusals without accepting extracted evidence.
    elif status == "refus":
        if (
            result is not None
            or refusal is None
            or error is not None
            or response["citations"]
        ):
            raise ValueError("Inconsistent DS3 refusal.")

    # Preserve technical errors without accepting evidence.
    elif status == "erreur":
        if (
            result is not None
            or refusal is not None
            or error is None
            or response["citations"]
        ):
            raise ValueError("Inconsistent DS3 technical error.")


def validate_ds3_live_response(
    response: Any,
    *,
    expected_case_id: str | None = None,
) -> None:
    """Require a successful, contract-compliant declared LIVE response."""

    validate_ds3_v2_response(
        response,
        expected_case_id=expected_case_id,
    )

    if response["mode"] != "live":
        raise ValueError("DS3 LIVE response required.")

    if response["status"] != "ok":
        raise ValueError("Successful DS3 response required.")

    # Reuse existing documentary reference checks.
    if not is_usable_document_response(response):
        raise ValueError(
            "Invalid DS3 documentary references."
        )

    # Declared LIVE metadata does not authenticate the source.
