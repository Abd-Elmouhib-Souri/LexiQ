"""Permanent tests for strict DS2 retrieval preparation."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_ds2_v1_pipeline import (
    make_valid_request,
)
from src.track_a_legal.v1_e2e_ds2_retrieval import (
    DS2RetrievalError,
    prepare_e2e_ds2_sources,
    _REQUEST_VALIDATOR,
    _RESPONSE_VALIDATOR,
)
from src.track_a_legal.tools.ds2_v1_legal_sources import (
    map_ds2_to_v1_legal_sources,
)


@pytest.fixture
def retrieval_inputs(valid_ds2_response):
    """Reuse existing DS4 and DS2 contract fixtures."""

    ds4_request = make_valid_request()
    response = deepcopy(valid_ds2_response)

    ds4_request["legal_sources"] = []

    ds2_request = {
        "contract_version": "legal_retrieval.v0",
        "request_id": "DS2-REQUEST-632",
        "query": "Recherche juridique relative au dossier.",
        "lang": "fr",
        "top_k": 10,
    }

    response["request_id"] = ds2_request["request_id"]

    assert _REQUEST_VALIDATOR.is_valid(ds2_request)
    assert _RESPONSE_VALIDATOR.is_valid(response)

    return {
        "ds4_request": ds4_request,
        "ds2_request": ds2_request,
    }, response


def make_provider(response, calls=None):
    """Simulate DS2 without requiring the LIVE corpus."""

    def provider(request, *, live):

        if calls is not None:
            calls.append((deepcopy(request), live))

        return deepcopy(response)

    return provider


def test_successful_retrieval(retrieval_inputs):
    """Map valid DS2 sources without altering original requests."""

    args, response = retrieval_inputs
    calls = []

    snapshot = deepcopy(args)

    result = prepare_e2e_ds2_sources(
        **args,
        retrieval_provider=make_provider(response, calls),
    )

    assert result["preparation_version"] == (
        "ds4_e2e_ds2_preparation.v1"
    )

    assert result["case_id"] == args["ds4_request"]["case_id"]
    assert result["request_id"] == args["ds4_request"]["request_id"]

    assert result["ds2_request_id"] == (
        args["ds2_request"]["request_id"]
    )

    assert result["retrieval_mode_requested"] == "live"
    assert result["retrieval_mode_reported"] == "live"
    assert result["retrieval_status"] == "ok"

    assert result["source_count"] == len(response["results"])
    assert result["sources_available"] is True
    assert result["request_response_correlation_validated"] is True

    assert result["original_ds2_request"] == args["ds2_request"]
    assert result["original_ds2_response"] == response

    assert result["prepared_request"]["legal_sources"] == (
        map_ds2_to_v1_legal_sources(response)
    )

    assert calls == [(args["ds2_request"], True)]
    assert args == snapshot


def test_original_ds4_fields_preserved(retrieval_inputs):
    """Only enrich the legal_sources field."""

    args, response = retrieval_inputs

    result = prepare_e2e_ds2_sources(
        **args,
        retrieval_provider=make_provider(response),
    )

    prepared = deepcopy(result["prepared_request"])
    original = deepcopy(args["ds4_request"])

    prepared.pop("legal_sources")
    original.pop("legal_sources")

    assert prepared == original


def test_legal_safety(retrieval_inputs):
    """Never convert a simulated retrieval into legal certification."""

    args, response = retrieval_inputs

    result = prepare_e2e_ds2_sources(
        **args,
        retrieval_provider=make_provider(response),
    )

    for field in (
        "automatic_fallback_used",
        "real_live_execution_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
    ):
        assert result[field] is False

    assert result["legal_conclusion"] is None


@pytest.mark.parametrize(
    "scenario",
    [
        "invalid_ds4_type",
        "invalid_ds2_type",
        "missing_ds4_case",
        "missing_ds4_request_id",
        "missing_ds2_request_id",
        "blank_ds2_request_id",
        "missing_contract_version",
        "wrong_contract_version",
        "missing_query",
        "empty_query",
        "invalid_reference_date",
        "invalid_reference_format",
        "invalid_top_k_min",
        "invalid_top_k_max",
        "invalid_language",
        "unexpected_field",
        "existing_legal_sources",
    ],
)
def test_reject_before_retrieval(retrieval_inputs, scenario):
    """Reject malformed requests before invoking DS2."""

    args, response = deepcopy(retrieval_inputs)

    ds4 = args["ds4_request"]
    ds2 = args["ds2_request"]

    if scenario == "invalid_ds4_type":
        args["ds4_request"] = []

    elif scenario == "invalid_ds2_type":
        args["ds2_request"] = []

    elif scenario == "missing_ds4_case":
        ds4.pop("case_id")

    elif scenario == "missing_ds4_request_id":
        ds4.pop("request_id")

    elif scenario == "missing_ds2_request_id":
        ds2.pop("request_id")

    elif scenario == "blank_ds2_request_id":
        ds2["request_id"] = " "

    elif scenario == "missing_contract_version":
        ds2.pop("contract_version")

    elif scenario == "wrong_contract_version":
        ds2["contract_version"] = "INVALID"

    elif scenario == "missing_query":
        ds2.pop("query")

    elif scenario == "empty_query":
        ds2["query"] = ""

    elif scenario == "invalid_reference_date":
        ds2["reference_date"] = "2026-02-30"

    elif scenario == "invalid_reference_format":
        ds2["reference_date"] = "28/11/2026"

    elif scenario == "invalid_top_k_min":
        ds2["top_k"] = 0

    elif scenario == "invalid_top_k_max":
        ds2["top_k"] = 51

    elif scenario == "invalid_language":
        ds2["lang"] = "en"

    elif scenario == "unexpected_field":
        ds2["unexpected"] = True

    elif scenario == "existing_legal_sources":
        ds4["legal_sources"] = [{"article_id": "EXISTING"}]

    calls = []
    snapshot = deepcopy(args)

    with pytest.raises(ValueError):

        prepare_e2e_ds2_sources(
            **args,
            retrieval_provider=make_provider(response, calls),
        )

    assert calls == []
    assert args == snapshot


@pytest.mark.parametrize(
    "scenario",
    [
        "invalid_response",
        "wrong_contract_version",
        "foreign_request_id",
        "null_request_id",
        "missing_mode",
        "mock_mode",
        "missing_status",
        "unknown_status",
        "empty_success",
        "missing_citations",
        "unexpected_field",
        "duplicate_article",
        "invalid_citation_page",
        "invalid_article_score",
        "invalid_article_version",
        "invalid_applicability_type",
    ],
)
def test_invalid_retrieval_response(retrieval_inputs, scenario):
    """Reject invalid responses without fallback."""

    args, response = deepcopy(retrieval_inputs)

    if scenario == "invalid_response":
        response = []

    elif scenario == "wrong_contract_version":
        response["contract_version"] = "INVALID"

    elif scenario == "foreign_request_id":
        response["request_id"] = "OTHER"

    elif scenario == "null_request_id":
        response["request_id"] = None

    elif scenario == "missing_mode":
        response.pop("mode")

    elif scenario == "mock_mode":
        response["mode"] = "mock"

    elif scenario == "missing_status":
        response.pop("status")

    elif scenario == "unknown_status":
        response["status"] = "UNKNOWN"

    elif scenario == "empty_success":
        response["results"] = []
        response["citations"] = []

    elif scenario == "missing_citations":
        response["citations"] = []

    elif scenario == "unexpected_field":
        response["unexpected"] = True

    elif scenario == "duplicate_article":
        response["results"].append(
            deepcopy(response["results"][0])
        )
        response["citations"].append(
            deepcopy(response["citations"][0])
        )

    elif scenario == "invalid_citation_page":
        response["citations"][0]["page"] = 0

    elif scenario == "invalid_article_score":
        response["results"][0]["score"] = 1.5

    elif scenario == "invalid_article_version":
        response["results"][0]["version"] = 0

    elif scenario == "invalid_applicability_type":
        response["results"][0][
            "applicable_at_reference_date"
        ] = 1

    calls = []
    snapshot = deepcopy(args)

    with pytest.raises(ValueError):

        prepare_e2e_ds2_sources(
            **args,
            retrieval_provider=make_provider(response, calls),
        )

    assert len(calls) == 1
    assert calls[0][1] is True
    assert args == snapshot


@pytest.mark.parametrize(
    "code",
    ["SOURCE_MANQUANTE", "HORS_SCOPE", "PARAM_INVALIDE"],
)
def test_valid_ds2_refusal(retrieval_inputs, code):
    """Respect valid DS2 refusals without inventing sources."""

    args, response = deepcopy(retrieval_inputs)

    response["status"] = "refus"
    response["results"] = []
    response["citations"] = []
    response["refus"] = {
        "code": code,
        "message_fr": "Recherche refusee.",
        "message_ar": "\u062a\u0645 \u0627\u0644\u0631\u0641\u0636",
    }

    response.pop("erreur", None)

    assert _RESPONSE_VALIDATOR.is_valid(response)

    calls = []

    with pytest.raises(
        DS2RetrievalError,
        match="DS2 retrieval did not succeed",
    ):

        prepare_e2e_ds2_sources(
            **args,
            retrieval_provider=make_provider(response, calls),
        )

    assert len(calls) == 1


def test_valid_ds2_error(retrieval_inputs):
    """Reject a contract-valid technical error."""

    args, response = deepcopy(retrieval_inputs)

    response["status"] = "erreur"
    response["results"] = []
    response["citations"] = []
    response["refus"] = None

    response["erreur"] = {
        "type": "TEST_ERROR",
        "message_fr": "Erreur technique.",
        "message_ar": "\u062e\u0637\u0623",
    }

    assert _RESPONSE_VALIDATOR.is_valid(response)

    with pytest.raises(DS2RetrievalError):

        prepare_e2e_ds2_sources(
            **args,
            retrieval_provider=make_provider(response),
        )


@pytest.mark.parametrize("provider", [None, True])
def test_missing_provider(retrieval_inputs, provider):
    """Require an application-configured retrieval provider."""

    args, _ = retrieval_inputs

    with pytest.raises(DS2RetrievalError):

        prepare_e2e_ds2_sources(
            **args,
            retrieval_provider=provider,
        )


def test_provider_exception_no_fallback(retrieval_inputs):
    """Never retry failed LIVE retrieval in mock mode."""

    args, _ = retrieval_inputs
    calls = []

    def provider(request, *, live):

        calls.append(live)
        raise RuntimeError("DS2 unavailable.")

    with pytest.raises(
        DS2RetrievalError,
        match="DS2 retrieval execution failed",
    ):

        prepare_e2e_ds2_sources(
            **args,
            retrieval_provider=provider,
        )

    assert calls == [True]


def test_provider_request_isolation(retrieval_inputs):
    """Prevent provider-side request mutation."""

    args, response = retrieval_inputs

    snapshot = deepcopy(args)

    def provider(request, *, live):

        request["query"] = "MODIFIED"

        return deepcopy(response)

    result = prepare_e2e_ds2_sources(
        **args,
        retrieval_provider=provider,
    )

    assert args == snapshot
    assert result["original_ds2_request"] == args["ds2_request"]


def test_output_isolation(retrieval_inputs):
    """Prevent output mutations from affecting original sources."""

    args, response = retrieval_inputs

    snapshot = deepcopy(args)
    response_snapshot = deepcopy(response)

    result = prepare_e2e_ds2_sources(
        **args,
        retrieval_provider=make_provider(response),
    )

    result["prepared_request"]["legal_sources"].clear()
    result["original_ds2_response"]["results"].clear()

    assert args == snapshot
    assert response == response_snapshot
