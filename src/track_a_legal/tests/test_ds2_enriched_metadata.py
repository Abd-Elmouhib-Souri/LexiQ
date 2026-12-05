"""Tests against the official enriched DS2 contract."""

from copy import deepcopy

import pytest

from src.track_a_legal import v1_ds2_adapter
from src.track_a_legal.tools.ds2_v1_legal_sources import (
    map_ds2_to_v1_legal_sources,
)
from src.track_a_legal.tools.ds2_to_ds4_adapter import (
    adapt_ds2_to_ds4,
    build_ds2_pillar_assessments,
)
from src.track_a_legal.tools.legal_reasoning import (
    prepare_legal_reasoning,
)


def test_repealed_pointer_retains_all_exclusion_reasons(valid_ds2_response):
    response = deepcopy(valid_ds2_response)
    response['results'][0].update(status='abroge', doc_kind='pointeur', citable=False)
    original = deepcopy(response)
    result = build_ds2_pillar_assessments(adapt_ds2_to_ds4(response))
    source, = result['legal_source_assessments']
    assert {'NON_CITABLE_LEGAL_SOURCE', 'POINTER_NOT_LEGAL_SUPPORT',
            'REPEALED_SOURCE_NOT_LEGAL_SUPPORT'} <= set(source['reasons'])
    assert source['eligible_for_legal_support'] is False
    assert response == original


@pytest.mark.parametrize(
    "metadata",
    [
        {"doc_kind": "article", "citable": True},
        {"doc_kind": "annexe", "citable": True},
        {"doc_kind": "section", "citable": True},
        {"doc_kind": "pointeur", "citable": False},
        {"doc_kind": "pointeur", "citable": True},
        {"citable": False},
        {"effective_from_origin": None},
        {"effective_from_origin": "override:hypothese:D84"},
        {"sector": None},
    ],
)
def test_both_adapters_preserve_metadata(
    valid_ds2_response, metadata
):
    response = deepcopy(valid_ds2_response)
    response["results"][0].update(metadata)
    original = deepcopy(response)

    assert v1_ds2_adapter.validate_ds2_response(response)

    mapped = map_ds2_to_v1_legal_sources(response)
    adapted = adapt_ds2_to_ds4(response)

    temporal = adapted["legal_temporal_sources"][0]

    for key, value in metadata.items():
        assert key in mapped[0]
        assert key in temporal
        assert mapped[0][key] == value
        assert temporal[key] == value

    # Exclusion must affect candidates, not diagnostic traceability.
    excluded = (
        metadata.get("citable") is False
        or metadata.get("doc_kind") == "pointeur"
    )

    article_id = response["results"][0]["article_id"]

    if excluded:
        assert adapted["legal_sources_used"] == []
        assert adapted["citations"] == []
        assert adapted["legal_source_trace_ids"] == [article_id]
    else:
        assert adapted["legal_sources_used"] == [article_id]
        assert adapted["citations"] == response["citations"]

    assessments = build_ds2_pillar_assessments(adapted)

    source = assessments["legal_source_assessments"][0]

    assert source["source_id"] == article_id
    assert source["eligible_for_legal_conclusion"] is False

    if excluded:
        assert source["status"] == "excluded_from_legal_support"

    # Verify abstention when all sources are explicitly excluded.
    reasoning = prepare_legal_reasoning(
        {"case_id": "CASE-TEST", "claims_analysis": []},
        response,
    )

    assert reasoning["status"] == (
        "insufficient_sources"
        if excluded
        else "pending_verification"
    )

    assert reasoning["legal_conclusion"] is None
    assert reasoning["citation_ids"] == []
    assert response == original


@pytest.mark.parametrize(
    "metadata",
    [
        {"doc_kind": None},
        {"doc_kind": "invalid"},
        {"citable": None},
        {"citable": "true"},
        {"effective_from_origin": 123},
        {"sector": 123},
    ],
)
def test_official_contract_rejects_invalid_metadata(
    valid_ds2_response, metadata
):
    # Invalid metadata must be rejected by the official contract.
    response = deepcopy(valid_ds2_response)
    response["results"][0].update(metadata)

    assert not v1_ds2_adapter.validate_ds2_response(response)

    with pytest.raises(ValueError):
        map_ds2_to_v1_legal_sources(response)

    with pytest.raises(ValueError):
        adapt_ds2_to_ds4(response)


def test_legacy_metadata_remains_absent(valid_ds2_response):
    # Never invent missing metadata for historical responses.
    response = deepcopy(valid_ds2_response)

    mapped = map_ds2_to_v1_legal_sources(response)
    adapted = adapt_ds2_to_ds4(response)

    for key in (
        "doc_kind",
        "citable",
        "effective_from_origin",
    ):
        assert key not in mapped[0]
        assert key not in adapted["legal_temporal_sources"][0]

    assert "legal_source_trace_ids" not in adapted


@pytest.fixture
def mixed_response(valid_ds2_response):
    # Build distinct synthetic articles and citations.
    response = deepcopy(valid_ds2_response)
    template = deepcopy(response["results"][0])

    response["results"] = []
    response["citations"] = []

    for source_id, metadata in [
        ("ART-1", {"citable": True}),
        ("PTR-1", {"doc_kind": "pointeur"}),
        ("NC-1", {"citable": False}),
        ("ART-2", {"doc_kind": "annexe", "citable": True}),
    ]:
        article = deepcopy(template)
        article["article_id"] = source_id
        article["version_group"] = "GROUP-" + source_id
        article["citation"]["page"] = len(response["results"]) + 1
        article.update(metadata)

        response["results"].append(article)
        response["citations"].append(
            deepcopy(article["citation"])
        )

    assert v1_ds2_adapter.validate_ds2_response(response)

    return response


def test_mixed_sources_filter_candidates_and_citations(mixed_response):
    # Preserve order, diagnostic metadata and original inputs.
    original = deepcopy(mixed_response)
    adapted = adapt_ds2_to_ds4(mixed_response)

    assert adapted["legal_sources_used"] == ["ART-1", "ART-2"]

    assert adapted["legal_source_trace_ids"] == [
        "ART-1", "PTR-1", "NC-1", "ART-2"
    ]

    assert adapted["citations"] == [
        mixed_response["citations"][0],
        mixed_response["citations"][3],
    ]

    assessments = build_ds2_pillar_assessments(adapted)

    assert [
        item["source_id"]
        for item in assessments["legal_source_assessments"]
    ] == adapted["legal_source_trace_ids"]

    assert [
        item["source_id"]
        for item in assessments["legal_source_assessments"]
        if item["status"] == "excluded_from_legal_support"
    ] == ["PTR-1", "NC-1"]

    reasoning = prepare_legal_reasoning(
        {"case_id": "CASE-MIXED", "claims_analysis": []},
        mixed_response,
    )

    assert reasoning["status"] == "pending_verification"
    assert reasoning["legal_conclusion"] is None
    assert reasoning["citation_ids"] == []
    assert mixed_response == original


@pytest.mark.parametrize(
    "candidate_ids",
    [
        ["ART-1", "PTR-1", "ART-2"],
        ["ART-1", "NC-1", "ART-2"],
        ["ART-1", "UNKNOWN", "ART-2"],
        ["ART-1", "ART-1", "ART-2"],
        ["ART-1"],
        ["ART-2", "ART-1"],
        None,
    ],
)
def test_reject_inconsistent_candidate_ids(
    mixed_response, candidate_ids
):
    # Reject candidate identifiers inconsistent with metadata.
    adapted = adapt_ds2_to_ds4(mixed_response)
    adapted["legal_sources_used"] = candidate_ids

    with pytest.raises(
        ValueError,
        match="Inconsistent DS2 candidate source identifiers",
    ):
        build_ds2_pillar_assessments(adapted)


@pytest.mark.parametrize(
    "mutation",
    ["remove", "reorder", "modify"],
)
def test_reject_inconsistent_ds2_citations(
    mixed_response, mutation
):
    # Exclusions must not weaken original citation validation.
    response = deepcopy(mixed_response)

    if mutation == "remove":
        response["citations"].pop(1)

    elif mutation == "reorder":
        response["citations"].reverse()

    elif mutation == "modify":
        response["citations"][1]["page"] = 999

    with pytest.raises(ValueError):
        adapt_ds2_to_ds4(response)

    reasoning = prepare_legal_reasoning(
        {"case_id": "CASE-MIXED", "claims_analysis": []},
        response,
    )

    assert reasoning["status"] == "insufficient_sources"
    assert reasoning["legal_conclusion"] is None
    assert reasoning["citation_ids"] == []
