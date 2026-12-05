"""Regression tests for citability-aware legal versioning."""

from copy import deepcopy

import pytest

from src.track_a_legal.v1_legal_version_validation import (
    validate_legal_versions,
    classify_version_diagnostics,
)


REFERENCE_DATE = "2026-03-01"


def make_source(source_id, **metadata):
    # Build a synthetic version with a coherent validity period.
    return {
        "source_id": source_id,
        "version_group": "GROUP-1",
        "effective_from": "2024-01-01",
        "effective_to": None,
        "applicable_at_reference_date": True,
        **metadata,
    }


@pytest.mark.parametrize(
    "metadata",
    [
        {"citable": False},
        {"doc_kind": "pointeur"},
        {"doc_kind": "pointeur", "citable": False},
        {"doc_kind": "pointeur", "citable": True},
    ],
)
def test_excluded_source_does_not_create_version_conflict(metadata):
    # Excluded sources cannot count as applicable candidates.
    sources = [
        make_source("ART-1"),
        make_source("EXCLUDED-1", **metadata),
    ]

    original = deepcopy(sources)
    errors = validate_legal_versions(sources, REFERENCE_DATE)

    assert not any(
        error["code"] == "MULTIPLE_APPLICABLE_VERSIONS"
        for error in errors
    )

    assert sources == original


def test_two_citable_versions_still_conflict():
    # Preserve the historical duplicate-version safeguard.
    sources = [
        make_source("ART-1", citable=True),
        make_source("ART-2", citable=True),
    ]

    errors = validate_legal_versions(sources, REFERENCE_DATE)

    assert {
        "code": "MULTIPLE_APPLICABLE_VERSIONS",
        "path": "legal_sources[1]",
    } in errors


@pytest.mark.parametrize(
    "metadata",
    [
        {"citable": False},
        {"doc_kind": "pointeur"},
        {"doc_kind": "pointeur", "citable": True},
    ],
)
def test_excluded_candidate_cannot_establish_coherence(metadata):
    # An excluded applicable version cannot legitimize a group.
    sources = [
        make_source("EXCLUDED-1", **metadata),
        make_source(
            "OLD-1",
            effective_from="2020-01-01",
            effective_to="2023-12-31",
            applicable_at_reference_date=False,
        ),
    ]

    result = classify_version_diagnostics(
        sources, REFERENCE_DATE
    )

    diagnostic = {
        "code": "NO_LONGER_EFFECTIVE",
        "path": "legal_sources[1]",
    }

    assert diagnostic in result["blocking"]
    assert diagnostic not in result["informational"]


def test_valid_candidate_preserves_historical_classification():
    # A coherent candidate preserves historical version handling.
    sources = [
        make_source("ART-1"),
        make_source(
            "OLD-1",
            effective_from="2020-01-01",
            effective_to="2023-12-31",
            applicable_at_reference_date=False,
        ),
    ]

    result = classify_version_diagnostics(
        sources, REFERENCE_DATE
    )

    assert {
        "code": "NO_LONGER_EFFECTIVE",
        "path": "legal_sources[1]",
    } in result["informational"]


@pytest.mark.parametrize(
    "metadata",
    [
        {"citable": False},
        {"doc_kind": "pointeur"},
    ],
)
def test_excluded_source_keeps_blocking_date_diagnostics(metadata):
    # Preserve individual diagnostics and original source indices.
    sources = [
        make_source("ART-1"),
        make_source(
            "EXCLUDED-1",
            effective_from="2027-01-01",
            applicable_at_reference_date=False,
            **metadata,
        ),
    ]

    result = classify_version_diagnostics(
        sources, REFERENCE_DATE
    )

    diagnostic = {
        "code": "NOT_YET_EFFECTIVE",
        "path": "legal_sources[1]",
    }

    assert diagnostic in result["blocking"]
    assert diagnostic not in result["informational"]

    # No diagnostic may disappear during classification.
    original = validate_legal_versions(
        sources, REFERENCE_DATE
    )

    assert len(original) == (
        len(result["blocking"]) +
        len(result["informational"])
    )

    for item in original:
        assert item in (
            result["blocking"] + result["informational"]
        )
