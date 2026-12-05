"""Security regression tests for S7/S8 rule consistency."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_v1_case_analysis import (
    make_valid_request,
)
from src.track_a_legal.v1_case_analysis import analyze_case_v1
from src.track_a_legal.v1_legal_deliverables_s7 import (
    generate_legal_deliverables_s7,
)
from src.track_a_legal.v1_legal_report_s8 import (
    generate_legal_report_s8,
)


@pytest.fixture
def inputs():
    # Build a request with candidate and excluded sources.
    request = make_valid_request()

    request["legal_sources"] = [
        {
            "article_id": source_id,
            "source_id": source_id,
            "reference": "Synthetic reference " + source_id,
            "text": "Synthetic legal text.",
            **metadata,
        }
        for source_id, metadata in [
            ("ART-1", {"citable": True}),
            ("ART-2", {}),
            ("PTR-1", {"doc_kind": "pointeur"}),
            ("NC-1", {"citable": False}),
        ]
    ]

    analysis = analyze_case_v1(request)
    s7 = generate_legal_deliverables_s7(analysis)

    return request, analysis, s7


def get_rules(s7):
    # Retrieve the legal-rule section.
    return next(
        section["content"]
        for section in s7["sections"]
        if section["section_id"] == "S7-03"
    )


@pytest.mark.parametrize(
    "mutation",
    [
        "inject_pointer",
        "inject_non_citable",
        "inject_unknown_source",
        "remove_rule",
        "modify_rule",
        "reorder_rules",
    ],
)
def test_s8_rejects_inconsistent_rules(inputs, mutation):
    request, analysis, s7 = inputs
    rules = get_rules(s7)

    assert [
        rule["source_id"] for rule in rules
    ] == ["ART-1", "ART-2"]

    # Simulate an inconsistent external S7 document.
    if mutation.startswith("inject_"):
        injected = deepcopy(rules[0])

        injected["source_id"] = {
            "inject_pointer": "PTR-1",
            "inject_non_citable": "NC-1",
            "inject_unknown_source": "UNKNOWN-1",
        }[mutation]

        rules.append(injected)

    elif mutation == "remove_rule":
        rules.pop()

    elif mutation == "modify_rule":
        rules[0]["eligible_for_legal_conclusion"] = True

    elif mutation == "reorder_rules":
        rules.reverse()

    original = deepcopy((request, analysis, s7))

    # Reject every inconsistent rule collection.
    with pytest.raises(
        ValueError,
        match="S7 legal rules inconsistent with DS4 analysis",
    ):
        generate_legal_report_s8(request, analysis, s7)

    assert (request, analysis, s7) == original


def test_s8_accepts_consistent_rules(inputs):
    # Preserve the normal report-generation workflow.
    request, analysis, s7 = inputs
    original = deepcopy((request, analysis, s7))

    report = generate_legal_report_s8(
        request, analysis, s7
    )

    assert len(report["sections"]) == 10
    assert report["document_status"] == "preparatory"
    assert report["lawyer_validated"] is False
    assert report["legal_conclusion"] is None

    assert (request, analysis, s7) == original
