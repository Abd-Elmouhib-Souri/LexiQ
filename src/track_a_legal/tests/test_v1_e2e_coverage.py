"""Permanent tests for strict E2E documentary and salary coverage."""

from copy import deepcopy

import pytest

from src.track_a_legal.v1_e2e_coverage import (
    validate_e2e_coverage,
)


@pytest.fixture
def coverage_inputs():
    """Prepare an independent expected coverage manifest."""

    return {
        "request": {
            "case_id": "CASE-624",
            "request_id": "REQUEST-624",
        },
        "expected_manifest": {
            "manifest_version": "ds4_e2e_coverage.v1",
            "case_id": "CASE-624",
            "request_id": "REQUEST-624",
            "expected_ds3_document_ids": [
                "DOC-001",
                "DOC-002",
            ],
            "expected_ds5_request_ids": [
                "SALARY-001",
                "SALARY-002",
            ],
        },
        "ds3_documents": [
            {
                "response": {
                    "case_id": "CASE-624",
                    "document_id": document_id,
                },
            }
            for document_id in ("DOC-001", "DOC-002")
        ],
        "ds5_exchanges": [
            {
                "case_id": "CASE-624",
                "request": {
                    "request_id": request_id,
                },
                "response": {
                    "request_id": request_id,
                },
            }
            for request_id in ("SALARY-001", "SALARY-002")
        ],
    }


def test_complete_coverage(coverage_inputs):
    """Validate exact documentary and salary coverage."""

    result = validate_e2e_coverage(**coverage_inputs)

    assert result["coverage_validated"] is True
    assert result["ds3_document_count"] == 2
    assert result["ds5_exchange_count"] == 2

    assert result["ds3_document_ids"] == [
        "DOC-001", "DOC-002"
    ]

    assert result["ds5_request_ids"] == [
        "SALARY-001", "SALARY-002"
    ]

    assert result["case_id"] == "CASE-624"
    assert result["request_id"] == "REQUEST-624"


@pytest.mark.parametrize(
    "mode",
    ["empty", "documents_only", "salary_only"],
)
def test_explicit_coverage_modes(coverage_inputs, mode):
    """Accept empty collections only when explicitly expected."""

    args = deepcopy(coverage_inputs)

    manifest = args["expected_manifest"]

    if mode in ("empty", "salary_only"):
        manifest["expected_ds3_document_ids"] = []
        args["ds3_documents"] = []

    if mode in ("empty", "documents_only"):
        manifest["expected_ds5_request_ids"] = []
        args["ds5_exchanges"] = []

    result = validate_e2e_coverage(**args)

    assert result["coverage_validated"] is True

    assert result["ds3_document_count"] == len(
        args["ds3_documents"]
    )

    assert result["ds5_exchange_count"] == len(
        args["ds5_exchanges"]
    )


def test_coverage_order_independence(coverage_inputs):
    """Normalize source and manifest ordering."""

    args = deepcopy(coverage_inputs)

    expected = validate_e2e_coverage(**args)

    args["ds3_documents"].reverse()
    args["ds5_exchanges"].reverse()

    args["expected_manifest"][
        "expected_ds3_document_ids"
    ].reverse()

    args["expected_manifest"][
        "expected_ds5_request_ids"
    ].reverse()

    assert validate_e2e_coverage(**args) == expected


def test_no_implicit_authenticity(coverage_inputs):
    """Keep coverage separate from authenticity and legal validation."""

    result = validate_e2e_coverage(**coverage_inputs)

    assert result["manifest_authenticity_verified"] is False
    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None


@pytest.mark.parametrize(
    "scenario,error",
    [
        ("invalid_request", "Invalid DS4 request"),
        ("missing_manifest", "Expected E2E coverage manifest"),
        ("invalid_manifest_type", "Expected E2E coverage manifest"),
        ("missing_manifest_field", "Invalid E2E coverage manifest structure"),
        ("extra_manifest_field", "Invalid E2E coverage manifest structure"),
        ("wrong_manifest_version", "Unsupported E2E coverage manifest version"),
        ("foreign_manifest_case", "E2E manifest case_id mismatch"),
        ("foreign_manifest_request", "E2E manifest request_id mismatch"),
        ("empty_case", "Invalid case_id"),
        ("empty_request", "Invalid request_id"),
        ("invalid_expected_documents", "Invalid expected DS3 document identifier collection"),
        ("invalid_expected_exchanges", "Invalid expected DS5 request identifier collection"),
        ("duplicate_expected_document", "Duplicate expected DS3 document identifier"),
        ("duplicate_expected_exchange", "Duplicate expected DS5 request identifier"),
        ("blank_expected_document", "Invalid expected DS3 document identifier"),
        ("numeric_expected_exchange", "Invalid expected DS5 request identifier"),
        ("invalid_ds3_collection", "Invalid E2E DS3 collection"),
        ("invalid_ds5_collection", "Invalid E2E DS5 collection"),
        ("invalid_document", "Invalid E2E DS3 document"),
        ("invalid_ds3_response", "Invalid E2E DS3 response"),
        ("foreign_ds3_case", "E2E DS3 case_id mismatch"),
        ("missing_document_id", "Invalid DS3 document_id"),
        ("duplicate_document", "Duplicate supplied DS3 document identifier"),
        ("invalid_exchange", "Invalid E2E DS5 exchange"),
        ("invalid_exchange_structure", "Invalid E2E DS5 exchange structure"),
        ("foreign_ds5_case", "E2E DS5 case_id mismatch"),
        ("invalid_ds5_request", "Invalid E2E DS5 request"),
        ("invalid_ds5_response", "Invalid E2E DS5 response"),
        ("missing_salary_request_id", "Invalid DS5 request_id"),
        ("foreign_salary_response", "E2E DS5 response request_id mismatch"),
        ("duplicate_exchange", "Duplicate supplied DS5 request identifier"),
        ("missing_document", "Missing expected DS3 documents"),
        ("missing_all_documents", "Missing expected DS3 documents"),
        ("unexpected_document", "Unexpected DS3 documents"),
        ("missing_exchange", "Missing expected DS5 exchanges"),
        ("missing_all_exchanges", "Missing expected DS5 exchanges"),
        ("unexpected_exchange", "Unexpected DS5 exchanges"),
        ("omitted_document_and_facts", "Missing expected DS3 documents"),
        ("omitted_all_contexts", "Missing expected DS3 documents"),
    ],
)
def test_reject_invalid_coverage(
    coverage_inputs, scenario, error
):
    """Reject omissions, additions and inconsistent identifiers."""

    args = deepcopy(coverage_inputs)

    request = args["request"]
    manifest = args["expected_manifest"]
    documents = args["ds3_documents"]
    exchanges = args["ds5_exchanges"]

    if scenario == "invalid_request":
        args["request"] = []

    elif scenario == "missing_manifest":
        args["expected_manifest"] = None

    elif scenario == "invalid_manifest_type":
        args["expected_manifest"] = []

    elif scenario == "missing_manifest_field":
        manifest.pop("expected_ds3_document_ids")

    elif scenario == "extra_manifest_field":
        manifest["manifest_authenticity_verified"] = True

    elif scenario == "wrong_manifest_version":
        manifest["manifest_version"] = "v999"

    elif scenario == "foreign_manifest_case":
        manifest["case_id"] = "OTHER"

    elif scenario == "foreign_manifest_request":
        manifest["request_id"] = "OTHER"

    elif scenario == "empty_case":
        request["case_id"] = ""

    elif scenario == "empty_request":
        request["request_id"] = ""

    elif scenario == "invalid_expected_documents":
        manifest["expected_ds3_document_ids"] = "INVALID"

    elif scenario == "invalid_expected_exchanges":
        manifest["expected_ds5_request_ids"] = {}

    elif scenario == "duplicate_expected_document":
        manifest["expected_ds3_document_ids"].append(
            "DOC-001"
        )

    elif scenario == "duplicate_expected_exchange":
        manifest["expected_ds5_request_ids"].append(
            "SALARY-001"
        )

    elif scenario == "blank_expected_document":
        manifest["expected_ds3_document_ids"][0] = ""

    elif scenario == "numeric_expected_exchange":
        manifest["expected_ds5_request_ids"][0] = 1

    elif scenario == "invalid_ds3_collection":
        args["ds3_documents"] = {}

    elif scenario == "invalid_ds5_collection":
        args["ds5_exchanges"] = None

    elif scenario == "invalid_document":
        documents[0] = None

    elif scenario == "invalid_ds3_response":
        documents[0]["response"] = []

    elif scenario == "foreign_ds3_case":
        documents[0]["response"]["case_id"] = "OTHER"

    elif scenario == "missing_document_id":
        documents[0]["response"].pop("document_id")

    elif scenario == "duplicate_document":
        documents.append(deepcopy(documents[0]))

    elif scenario == "invalid_exchange":
        exchanges[0] = None

    elif scenario == "invalid_exchange_structure":
        exchanges[0]["unexpected"] = True

    elif scenario == "foreign_ds5_case":
        exchanges[0]["case_id"] = "OTHER"

    elif scenario == "invalid_ds5_request":
        exchanges[0]["request"] = []

    elif scenario == "invalid_ds5_response":
        exchanges[0]["response"] = None

    elif scenario == "missing_salary_request_id":
        exchanges[0]["request"].pop("request_id")

    elif scenario == "foreign_salary_response":
        exchanges[0]["response"]["request_id"] = "OTHER"

    elif scenario == "duplicate_exchange":
        exchanges.append(deepcopy(exchanges[0]))

    elif scenario == "missing_document":
        documents.pop()

    elif scenario == "missing_all_documents":
        documents.clear()

    elif scenario == "unexpected_document":

        extra = deepcopy(documents[0])
        extra["response"]["document_id"] = "DOC-999"
        documents.append(extra)

    elif scenario == "missing_exchange":
        exchanges.pop()

    elif scenario == "missing_all_exchanges":
        exchanges.clear()

    elif scenario == "unexpected_exchange":

        extra = deepcopy(exchanges[0])
        extra["request"]["request_id"] = "SALARY-999"
        extra["response"]["request_id"] = "SALARY-999"
        exchanges.append(extra)

    elif scenario == "omitted_document_and_facts":

        documents.pop()

        # The independent manifest still expects both documents.
        request["document_facts"] = []

    elif scenario == "omitted_all_contexts":

        documents.clear()
        exchanges.clear()

        request["document_facts"] = []

    snapshot = deepcopy(args)

    with pytest.raises(ValueError, match=error):
        validate_e2e_coverage(**args)

    assert args == snapshot


def test_coverage_output_isolation(coverage_inputs):
    """Protect the manifest and source inputs from output mutation."""

    snapshot = deepcopy(coverage_inputs)

    result = validate_e2e_coverage(**coverage_inputs)

    result["ds3_document_ids"].clear()
    result["ds5_request_ids"].clear()

    assert coverage_inputs == snapshot
