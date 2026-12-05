"""Permanent tests for DS2 semantic and temporal validation."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_v1_e2e_ds2_retrieval import (
    retrieval_inputs,
)
from src.track_a_legal.v1_e2e_ds2_semantic_validation import (
    validate_ds2_semantics,
)


@pytest.fixture
def semantic_inputs(retrieval_inputs):
    """Prepare a controlled semantic and temporal reference."""

    args, response = deepcopy(retrieval_inputs)

    ds4 = args["ds4_request"]
    ds2 = args["ds2_request"]

    ds4["reference_date"] = "2025-06-15"
    ds2["reference_date"] = "2025-06-15"
    ds2["top_k"] = 10

    article = deepcopy(response["results"][0])

    article["article_id"] = "ARTICLE-634-V1"
    article["version_group"] = "GROUP-634"
    article["version"] = 1
    article["effective_from"] = "2020-01-01"
    article["effective_to"] = None
    article["applicable_at_reference_date"] = True
    article["page"] = article["citation"]["page"]

    response["results"] = [article]
    response["citations"] = [
        deepcopy(article["citation"])
    ]

    return {
        "ds4_request": ds4,
        "ds2_request": ds2,
        "ds2_response": response,
    }


def add_historical_version(args):
    """Add a second known version within the same group."""

    response = args["ds2_response"]

    historical = deepcopy(response["results"][0])

    historical["article_id"] = "ARTICLE-634-V2"
    historical["version"] = 2
    historical["effective_from"] = "2026-01-01"
    historical["effective_to"] = None
    historical["applicable_at_reference_date"] = False

    historical["page"] = 99
    historical["citation"]["page"] = 99

    response["results"].append(historical)
    response["citations"].append(
        deepcopy(historical["citation"])
    )


def test_valid_semantic_response(semantic_inputs):
    """Validate a coherent semantic retrieval response."""

    result = validate_ds2_semantics(**semantic_inputs)

    assert result["semantic_constraints_validated"] is True
    assert result["article_count"] == 1
    assert result["citation_count"] == 1
    assert result["version_group_count"] == 1
    assert result["applicable_version_count"] == 1
    assert result["reference_date"] == "2025-06-15"
    assert result["explicit_reference_date_available"] is True


def test_all_returned_versions_preserved(semantic_inputs):
    """Preserve applicable and non-applicable article versions."""

    args = deepcopy(semantic_inputs)

    add_historical_version(args)

    snapshot = deepcopy(args)

    result = validate_ds2_semantics(**args)

    assert result["article_count"] == 2
    assert result["version_group_count"] == 1
    assert result["applicable_version_count"] == 1
    assert result["returned_versions_preserved"] is True

    assert args == snapshot


def test_top_k_counts_groups_not_versions(semantic_inputs):
    """Implement D17 group-based retrieval limits."""

    args = deepcopy(semantic_inputs)

    add_historical_version(args)

    args["ds2_request"]["top_k"] = 1

    result = validate_ds2_semantics(**args)

    assert result["article_count"] == 2
    assert result["version_group_count"] == 1
    assert result["top_k"] == 1


def test_no_applicable_version(semantic_inputs):
    """Do not invent an applicable version."""

    args = deepcopy(semantic_inputs)

    args["ds2_response"]["results"][0][
        "applicable_at_reference_date"
    ] = False

    result = validate_ds2_semantics(**args)

    assert result["applicable_version_count"] == 0


def test_missing_reference_date(semantic_inputs):
    """Preserve an unspecified reference date without inference."""

    args = deepcopy(semantic_inputs)

    args["ds4_request"]["reference_date"] = None
    args["ds2_request"]["reference_date"] = None

    result = validate_ds2_semantics(**args)

    assert result["reference_date"] is None
    assert result["explicit_reference_date_available"] is False
    assert result[
        "independent_temporal_applicability_verified"
    ] is False


def test_missing_page_preserved(semantic_inputs):
    """Preserve absent page coordinates without inventing them."""

    args = deepcopy(semantic_inputs)

    response = args["ds2_response"]

    response["results"][0]["page"] = None
    response["results"][0]["citation"]["page"] = None
    response["citations"][0]["page"] = None

    result = validate_ds2_semantics(**args)

    assert result["semantic_constraints_validated"] is True
    assert response["citations"][0]["page"] is None


@pytest.mark.parametrize(
    "reference_date",
    ["2020-01-01", "2025-06-15"],
)
def test_effective_interval_boundaries(
    semantic_inputs, reference_date
):
    """Accept the configured inclusive interval boundaries."""

    args = deepcopy(semantic_inputs)

    args["ds4_request"]["reference_date"] = reference_date
    args["ds2_request"]["reference_date"] = reference_date

    article = args["ds2_response"]["results"][0]

    article["effective_from"] = "2020-01-01"
    article["effective_to"] = "2025-06-15"

    result = validate_ds2_semantics(**args)

    assert result["applicable_version_count"] == 1


def test_no_automatic_legal_certification(semantic_inputs):
    """Keep semantic consistency separate from legal validity."""

    result = validate_ds2_semantics(**semantic_inputs)

    for field in (
        "corpus_version_completeness_verified",
        "independent_temporal_applicability_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
    ):
        assert result[field] is False

    assert result["legal_conclusion"] is None


@pytest.mark.parametrize(
    "scenario",
    [
        "invalid_inputs",
        "wrong_contract",
        "mock_response",
        "refused_response",
        "missing_request_id",
        "foreign_request_id",
        "different_reference_dates",
        "missing_ds2_reference_date",
        "invalid_ds4_date",
        "invalid_ds2_date",
        "empty_articles",
        "empty_citations",
        "citation_count_mismatch",
        "invalid_article",
        "blank_article_id",
        "duplicate_article",
        "blank_version_group",
        "invalid_version",
        "numeric_boolean_version",
        "duplicate_group_version",
        "invalid_article_citation",
        "invalid_global_citation",
        "modified_global_citation",
        "reversed_citation_order",
        "invalid_article_page",
        "invalid_citation_page",
        "page_mismatch",
        "invalid_effective_from",
        "invalid_effective_to",
        "inverted_interval",
        "future_applicable_version",
        "expired_applicable_version",
        "invalid_applicability",
        "multiple_applicable_versions",
        "invalid_top_k",
        "numeric_boolean_top_k",
        "top_k_group_limit_exceeded",
    ],
)
def test_reject_semantic_inconsistency(
    semantic_inputs, scenario
):
    """Reject structural, citation and temporal contradictions."""

    args = deepcopy(semantic_inputs)

    ds4 = args["ds4_request"]
    request = args["ds2_request"]
    response = args["ds2_response"]

    article = response["results"][0]

    if scenario == "invalid_inputs":
        args["ds4_request"] = []

    elif scenario == "wrong_contract":
        response["contract_version"] = "INVALID"

    elif scenario == "mock_response":
        response["mode"] = "mock"

    elif scenario == "refused_response":
        response["status"] = "refus"

    elif scenario == "missing_request_id":
        request.pop("request_id")

    elif scenario == "foreign_request_id":
        response["request_id"] = "OTHER"

    elif scenario == "different_reference_dates":
        request["reference_date"] = "2024-01-01"

    elif scenario == "missing_ds2_reference_date":
        request.pop("reference_date")

    elif scenario == "invalid_ds4_date":
        ds4["reference_date"] = "2025-02-30"

    elif scenario == "invalid_ds2_date":
        request["reference_date"] = "15/06/2025"

    elif scenario == "empty_articles":
        response["results"] = []

    elif scenario == "empty_citations":
        response["citations"] = []

    elif scenario == "citation_count_mismatch":
        response["citations"].append(
            deepcopy(article["citation"])
        )

    elif scenario == "invalid_article":
        response["results"][0] = None

    elif scenario == "blank_article_id":
        article["article_id"] = ""

    elif scenario == "duplicate_article":

        response["results"].append(deepcopy(article))
        response["citations"].append(
            deepcopy(article["citation"])
        )

    elif scenario == "blank_version_group":
        article["version_group"] = " "

    elif scenario == "invalid_version":
        article["version"] = 0

    elif scenario == "numeric_boolean_version":
        article["version"] = True

    elif scenario == "duplicate_group_version":

        add_historical_version(args)
        response["results"][1]["version"] = 1

    elif scenario == "invalid_article_citation":
        article["citation"] = []

    elif scenario == "invalid_global_citation":
        response["citations"][0] = []

    elif scenario == "modified_global_citation":
        response["citations"][0]["source_file"] = "OTHER.pdf"

    elif scenario == "reversed_citation_order":

        add_historical_version(args)

        article["page"] = 1
        article["citation"]["page"] = 1
        response["citations"][0]["page"] = 1

        response["citations"].reverse()

    elif scenario == "invalid_article_page":
        article["page"] = 0

    elif scenario == "invalid_citation_page":

        article["citation"]["page"] = 0
        response["citations"][0]["page"] = 0

    elif scenario == "page_mismatch":

        article["page"] = 1
        article["citation"]["page"] = 2
        response["citations"][0]["page"] = 2

    elif scenario == "invalid_effective_from":
        article["effective_from"] = "2025-02-30"

    elif scenario == "invalid_effective_to":
        article["effective_to"] = "INVALID"

    elif scenario == "inverted_interval":
        article["effective_from"] = "2025-01-01"
        article["effective_to"] = "2024-01-01"

    elif scenario == "future_applicable_version":
        article["effective_from"] = "2026-01-01"

    elif scenario == "expired_applicable_version":
        article["effective_to"] = "2024-12-31"

    elif scenario == "invalid_applicability":
        article["applicable_at_reference_date"] = 1

    elif scenario == "multiple_applicable_versions":

        add_historical_version(args)

        second = response["results"][1]

        second["effective_from"] = "2024-01-01"
        second["applicable_at_reference_date"] = True

    elif scenario == "invalid_top_k":
        request["top_k"] = 51

    elif scenario == "numeric_boolean_top_k":
        request["top_k"] = True

    elif scenario == "top_k_group_limit_exceeded":

        add_historical_version(args)

        response["results"][1]["version_group"] = "GROUP-OTHER"
        request["top_k"] = 1

    snapshot = deepcopy(args)

    with pytest.raises(ValueError):
        validate_ds2_semantics(**args)

    assert args == snapshot


def test_original_input_isolation(semantic_inputs):
    """Ensure semantic validation never mutates original sources."""

    snapshot = deepcopy(semantic_inputs)

    result = validate_ds2_semantics(**semantic_inputs)

    result["reference_date"] = "MODIFIED"

    assert semantic_inputs == snapshot
