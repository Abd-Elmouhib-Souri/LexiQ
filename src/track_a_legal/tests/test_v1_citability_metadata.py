"""Regression tests for explicit legal-source citability."""

from copy import deepcopy

import pytest

from src.track_a_legal.v1_five_pillars import build_five_pillars
from src.track_a_legal.v1_legal_source_validation import (
    assess_legal_source,
)


@pytest.mark.parametrize(
    "metadata, expected",
    [
        ({}, set()),
        ({"doc_kind": "article", "citable": True}, set()),
        ({"doc_kind": "annexe", "citable": True}, set()),
        ({"doc_kind": "section", "citable": True}, set()),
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
    ],
)
def test_explicit_citability_metadata(metadata, expected):
    # Check explicit exclusion reasons independently of other checks.
    source = {
        "article_id": "ART-1",
        "source_id": "SRC-1",
        "reference": "Article 1",
        "text": "Synthetic legal text.",
        **metadata,
    }

    original = deepcopy(source)
    assessment = assess_legal_source(source)

    exclusion_codes = {
        "NON_CITABLE_LEGAL_SOURCE",
        "POINTER_NOT_LEGAL_SUPPORT",
        "CITABILITY_METADATA_CONTRADICTION",
    }

    assert set(assessment["reasons"]) & exclusion_codes == expected

    if expected:
        assert assessment["eligible_for_legal_support"] is False

    assert source == original


@pytest.mark.parametrize(
    "reason",
    [
        "NON_CITABLE_LEGAL_SOURCE",
        "POINTER_NOT_LEGAL_SUPPORT",
        "CITABILITY_METADATA_CONTRADICTION",
    ],
)
@pytest.mark.parametrize("temporal_only", [False, True])
def test_excluded_source_cannot_become_rule(reason, temporal_only):
    # Exclusions must work through either assessment channel.
    analysis = {
        "case_id": "CASE-1",
        "claim_traceability": [],
        "legal_source_assessments": [{
            "source_id": "SRC-1",
            "eligible_for_legal_support": False,
            "reasons": [] if temporal_only else [reason],
        }],
        "legal_temporal_assessments": [{
            "source_id": "SRC-1",
            "temporal_eligibility": "not_confirmed",
            "reasons": [reason] if temporal_only else [],
        }],
    }

    original = deepcopy(analysis)
    result = build_five_pillars(analysis)

    assert result["pillars"]["regles"] == []
    assert result["pillars"]["interpretation"][0]["status"] == "blocked"
    assert result["legal_conclusion"] is None
    assert analysis == original


def test_mixed_sources_preserve_candidate_order():
    # Excluded sources must not remove valid candidate references.
    analysis = {
        "case_id": "CASE-1",
        "claim_traceability": [],
        "legal_source_assessments": [
            {"source_id": "SRC-1", "reasons": []},
            {
                "source_id": "PTR-1",
                "reasons": ["POINTER_NOT_LEGAL_SUPPORT"],
            },
            {"source_id": "SRC-2", "reasons": []},
        ],
        "legal_temporal_assessments": [],
    }

    result = build_five_pillars(analysis)
    rules = result["pillars"]["regles"]

    assert [rule["source_id"] for rule in rules] == [
        "SRC-1", "SRC-2"
    ]

    assert all(
        rule["eligible_for_legal_conclusion"] is False
        for rule in rules
    )

    assert result["legal_conclusion"] is None
