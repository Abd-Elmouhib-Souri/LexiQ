"""Integration tests for mandatory DS2 semantic validation."""

from copy import deepcopy

import pytest

import src.track_a_legal.v1_e2e_ds2_retrieval as retrieval

from src.track_a_legal.tests.test_v1_e2e_ds2_retrieval import (
    retrieval_inputs,
    make_provider,
)
from src.track_a_legal.tests.test_v1_e2e_ds2_semantic_validation import (
    semantic_inputs,
    add_historical_version,
)


def prepare(args):
    """Execute the complete strict retrieval preparation."""

    return retrieval.prepare_e2e_ds2_sources(
        ds4_request=args["ds4_request"],
        ds2_request=args["ds2_request"],
        retrieval_provider=make_provider(
            args["ds2_response"]
        ),
    )


def test_integrated_semantic_validation(semantic_inputs):
    """Expose the actual semantic qualification result."""

    args = deepcopy(semantic_inputs)

    result = prepare(args)

    semantic = result["semantic_validation"]

    assert semantic["semantic_constraints_validated"] is True
    assert semantic["article_count"] == result["source_count"]
    assert semantic["reference_date"] == "2025-06-15"

    assert semantic[
        "corpus_version_completeness_verified"
    ] is False


def test_exact_article_identity_preserved(semantic_inputs):
    """Preserve article identifiers without modification."""

    args = deepcopy(semantic_inputs)

    result = prepare(args)

    expected_ids = [
        article["article_id"]
        for article in args["ds2_response"]["results"]
    ]

    mapped_ids = [
        article["article_id"]
        for article in result["prepared_request"]["legal_sources"]
    ]

    assert mapped_ids == expected_ids


def test_all_versions_preserved(semantic_inputs):
    """Preserve every returned version within a legal group."""

    args = deepcopy(semantic_inputs)

    add_historical_version(args)

    args["ds2_request"]["top_k"] = 1

    result = prepare(args)

    assert result["source_count"] == 2

    assert result["semantic_validation"][
        "version_group_count"
    ] == 1

    assert [
        item["article_id"]
        for item in result["prepared_request"]["legal_sources"]
    ] == [
        item["article_id"]
        for item in args["ds2_response"]["results"]
    ]


@pytest.mark.parametrize(
    "scenario",
    [
        "citation_mismatch",
        "page_mismatch",
        "duplicate_version",
        "multiple_applicable_versions",
        "reference_date_mismatch",
        "future_applicable_version",
        "expired_applicable_version",
        "inverted_interval",
        "top_k_exceeded",
    ],
)
def test_invalid_semantics_never_reach_mapper(
    semantic_inputs, monkeypatch, scenario
):
    """Reject semantic inconsistencies before mapping."""

    args = deepcopy(semantic_inputs)

    response = args["ds2_response"]
    article = response["results"][0]

    if scenario == "citation_mismatch":
        response["citations"][0]["source_file"] = "OTHER.pdf"

    elif scenario == "page_mismatch":
        article["page"] = 999

    elif scenario == "duplicate_version":

        add_historical_version(args)
        response["results"][1]["version"] = 1

    elif scenario == "multiple_applicable_versions":

        add_historical_version(args)

        response["results"][1]["effective_from"] = "2024-01-01"

        response["results"][1][
            "applicable_at_reference_date"
        ] = True

    elif scenario == "reference_date_mismatch":
        args["ds2_request"]["reference_date"] = "2024-01-01"

    elif scenario == "future_applicable_version":
        article["effective_from"] = "2026-01-01"

    elif scenario == "expired_applicable_version":
        article["effective_to"] = "2024-12-31"

    elif scenario == "inverted_interval":
        article["effective_from"] = "2025-01-01"
        article["effective_to"] = "2024-01-01"

    elif scenario == "top_k_exceeded":

        add_historical_version(args)

        response["results"][1]["version_group"] = "OTHER"

        args["ds2_request"]["top_k"] = 1

    calls = []

    def forbidden_mapper(*args, **kwargs):

        calls.append(True)

        raise AssertionError(
            "Mapper reached despite semantic failure."
        )

    monkeypatch.setattr(
        retrieval,
        "map_ds2_to_v1_legal_sources",
        forbidden_mapper,
    )

    with pytest.raises(ValueError):
        prepare(args)

    assert calls == []


@pytest.mark.parametrize(
    "scenario",
    [
        "omitted_article",
        "added_article",
        "replaced_article",
        "reversed_articles",
        "duplicated_article",
    ],
)
def test_reject_defective_mapper(
    semantic_inputs, monkeypatch, scenario
):
    """Reject mapping defects even after successful validation."""

    args = deepcopy(semantic_inputs)

    add_historical_version(args)

    original_mapper = retrieval.map_ds2_to_v1_legal_sources

    def defective_mapper(response):

        mapped = original_mapper(response)

        if scenario == "omitted_article":
            mapped.pop()

        elif scenario == "added_article":
            mapped.append(deepcopy(mapped[0]))

        elif scenario == "replaced_article":
            mapped[0]["article_id"] = "UNEXPECTED"

        elif scenario == "reversed_articles":
            mapped.reverse()

        elif scenario == "duplicated_article":
            mapped[1] = deepcopy(mapped[0])

        return mapped

    monkeypatch.setattr(
        retrieval,
        "map_ds2_to_v1_legal_sources",
        defective_mapper,
    )

    with pytest.raises(
        retrieval.DS2RetrievalError,
        match="DS2 mapped article",
    ):
        prepare(args)


def test_integrated_input_isolation(semantic_inputs):
    """Protect original requests and legal sources."""

    args = deepcopy(semantic_inputs)

    snapshot = deepcopy(args)

    result = prepare(args)

    result["prepared_request"]["legal_sources"].clear()

    result["semantic_validation"]["article_count"] = 0

    assert args == snapshot


def test_no_automatic_legal_certification(semantic_inputs):
    """Preserve all legal safety restrictions."""

    result = prepare(semantic_inputs)

    for context in (
        result,
        result["semantic_validation"],
    ):

        assert context["official_authenticity_confirmed"] is False
        assert context["lawyer_validated"] is False
        assert context["legal_conclusion"] is None

    assert result["real_live_execution_verified"] is False
    assert result["automatic_fallback_used"] is False
