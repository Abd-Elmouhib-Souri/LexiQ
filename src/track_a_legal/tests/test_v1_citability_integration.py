"""Integration tests for legal-source citability."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_v1_case_analysis import (
    make_valid_request,
)
from src.track_a_legal.v1_handler import handle_v1
from src.track_a_legal.v1_case_analysis import analyze_case_v1
from src.track_a_legal.v1_legal_deliverables_s7 import (
    generate_legal_deliverables_s7,
)
from src.track_a_legal.v1_legal_report_s8 import (
    generate_legal_report_s8,
)


EXCLUSIONS = [
    (
        {"citable": False},
        {"NON_CITABLE_LEGAL_SOURCE"},
    ),
    (
        {"doc_kind": "pointeur"},
        {"POINTER_NOT_LEGAL_SUPPORT"},
    ),
    (
        {"doc_kind": "pointeur", "citable": False},
        {
            "NON_CITABLE_LEGAL_SOURCE",
            "POINTER_NOT_LEGAL_SUPPORT",
        },
    ),
    (
        {"doc_kind": "pointeur", "citable": True},
        {
            "POINTER_NOT_LEGAL_SUPPORT",
            "CITABILITY_METADATA_CONTRADICTION",
        },
    ),
]


def make_source(source_id, **metadata):
    # Reuse the existing DS4 traceability structure.
    return {
        "article_id": source_id,
        "source_id": source_id,
        "reference": "Synthetic reference " + source_id,
        "text": "Synthetic legal text.",
        **metadata,
    }


def get_section(document, section_id):
    # Retrieve a section without depending on its position.
    return next(
        section["content"]
        for section in document["sections"]
        if section["section_id"] == section_id
    )


def find_values(value, key):
    # Recursively retrieve diagnostic values.
    if isinstance(value, dict):
        for name, item in value.items():
            if name == key:
                yield item
            yield from find_values(item, key)

    elif isinstance(value, list):
        for item in value:
            yield from find_values(item, key)


@pytest.mark.parametrize("metadata,expected", EXCLUSIONS)
@pytest.mark.parametrize("mixed", [False, True])
def test_citability_across_handler_s7_s8(
    metadata, expected, mixed
):
    request = make_valid_request()

    request["legal_sources"] = [
        make_source("EXCLUDED-1", **metadata),
    ]

    candidate_ids = []

    if mixed:
        request["legal_sources"].insert(
            0, make_source("ART-1", citable=True)
        )
        request["legal_sources"].append(
            make_source("ART-2")
        )
        candidate_ids = ["ART-1", "ART-2"]

    original_request = deepcopy(request)

    # Validate public response filtering.
    response = handle_v1(request)

    assert response["status"] == "ok"
    assert response["result"]["legal_sources_used"] == candidate_ids
    assert response["result"]["legal_conclusion"] is None
    assert response["citations"] == []

    # Preserve excluded-source assessments.
    analysis = analyze_case_v1(request)
    original_analysis = deepcopy(analysis)

    assessment = next(
        item
        for item in analysis["legal_source_assessments"]
        if item["source_id"] == "EXCLUDED-1"
    )

    assert assessment["eligible_for_legal_support"] is False
    assert expected.issubset(set(assessment["reasons"]))

    # Excluded sources must never appear as S7 rules.
    s7 = generate_legal_deliverables_s7(analysis)
    original_s7 = deepcopy(s7)

    rules = get_section(s7, "S7-03")

    assert [
        rule["source_id"] for rule in rules
    ] == candidate_ids

    # S8 must retain the exclusion diagnostics.
    report = generate_legal_report_s8(
        request, analysis, s7
    )

    excluded_groups = list(
        find_values(report, "excluded_legal_sources")
    )

    assert len(excluded_groups) == 1

    excluded = next(
        item
        for item in excluded_groups[0]
        if item["source_id"] == "EXCLUDED-1"
    )

    assert expected.issubset(set(excluded["reasons"]))
    assert excluded["eligible_for_legal_conclusion"] is False

    # No automatic legal conclusion or lawyer validation.
    for document in (s7, report):
        assert document["document_status"] == "preparatory"
        assert document["lawyer_validated"] is False

        assert all(
            value is None
            for value in find_values(
                document, "legal_conclusion"
            )
        )

    # Preserve all original inputs.
    assert request == original_request
    assert analysis == original_analysis
    assert s7 == original_s7
