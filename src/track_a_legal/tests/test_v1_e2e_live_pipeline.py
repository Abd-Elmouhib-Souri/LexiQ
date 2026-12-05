"""Permanent qualification of the combined DS2/DS3/DS4/DS5 pipeline."""

from src.track_a_legal.tests.test_v1_e2e_orchestrator import (
    make_correlation_provider,
)

from copy import deepcopy

import pytest

import src.track_a_legal.v1_e2e_orchestrator as orchestration

from src.track_a_legal.v1_e2e_orchestrator import (
    StrictDS4E2EOrchestrator,
)
from src.track_a_legal.tests.test_v1_e2e_orchestrator import (
    e2e_inputs,
    mixed_inputs,
    multi_reviewed_inputs,
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
    make_reference_backend,
)
from src.track_a_legal.tests.test_v1_e2e_ds2_retrieval import (
    retrieval_inputs,
)
from src.track_a_legal.tools.ds2_v1_legal_sources import (
    map_ds2_to_v1_legal_sources,
)



from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint as authorization_fingerprint,
)


def make_ds2_authorization_provider(
    manifest_decision,
    calls=None,
):
    """Return a fixed independently stored authorization."""

    reference = deepcopy(
        manifest_decision.ds2_authorization_decision
    )

    def provider(**scope):

        if calls is not None:
            calls.append("authorization")

        return deepcopy(reference)

    return provider


@pytest.fixture
def live_inputs(e2e_inputs, retrieval_inputs):
    """Combine previously qualified component fixtures."""

    inputs, manifest_decision, reviews = deepcopy(
        e2e_inputs
    )

    ds2_inputs, ds2_response = deepcopy(
        retrieval_inputs
    )

    ds2_request = ds2_inputs["ds2_request"]

    # Keep the legal reference date aligned across components.
    reference_date = inputs["request"].get(
        "reference_date"
    )

    ds2_request["reference_date"] = reference_date

    inputs["request"]["legal_sources"] = []

    inputs["ds2_request"] = ds2_request


    # Store authorization before any negative-test mutations.
    manifest_decision.ds2_authorization_decision = {
        "authorization_version": (
            "ds4_ds2_retrieval_authorization.v1"
        ),
        "case_id": inputs["request"]["case_id"],
        "request_id": inputs["request"]["request_id"],
        "ds2_request_id": ds2_request["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "authorization_current": True,
        "retrieval_scope_authorized": True,
        "expected_ds4_request_sha256": (
            authorization_fingerprint(inputs["request"])
        ),
        "expected_ds2_request_sha256": (
            authorization_fingerprint(ds2_request)
        ),
    }

    return (
        inputs,
        manifest_decision,
        reviews,
        ds2_response,
    )


def make_orchestrator(
    manifest_decision,
    reviews,
    ds2_response,
    calls=None,
):
    """Configure independently stored test-only providers."""

    def manifest_provider(**scope):

        if calls is not None:
            calls.append("manifest")

        return deepcopy(manifest_decision)

    def retrieval_provider(request, *, live):

        assert live is True

        if calls is not None:
            calls.append("ds2")

        return deepcopy(ds2_response)

    return StrictDS4E2EOrchestrator(
        ds2_authorization_provider=make_ds2_authorization_provider(manifest_decision, calls),
        correlation_provider=make_correlation_provider(manifest_decision, calls),
        manifest_provider=manifest_provider,
        review_verifier=make_reference_backend(reviews),
        retrieval_provider=retrieval_provider,
    )


def test_complete_live_execution_path(live_inputs):
    """Execute all four components using a real DS4 engine."""

    inputs, manifest, reviews, response = live_inputs

    snapshot = deepcopy(inputs)

    calls = []

    orchestrator = make_orchestrator(
        manifest,
        reviews,
        response,
        calls,
    )

    result = orchestrator.run_live(**inputs)

    assert calls == ["manifest", "correlation", "authorization", "ds2"]

    assert result["pipeline_version"] == "ds4_strict_e2e.v1"

    assert result["execution_scope"] == (
        "configured_ds2_retrieval"
    )

    assert result["pipeline_status"] == "preparatory"

    assert result["coverage_validated"] is True

    assert result["coverage_summary"] == {
        "ds3_document_count": 2,
        "ds5_exchange_count": 9,
    }

    assert result["ds2_retrieval_provider_invoked"] is True

    retrieval = result["ds2_retrieval_context"]

    assert retrieval["retrieval_mode_requested"] == "live"
    assert retrieval["retrieval_mode_reported"] == "live"
    assert retrieval["retrieval_status"] == "ok"

    assert retrieval["source_count"] == len(
        response["results"]
    )

    assert retrieval["semantic_validation"][
        "semantic_constraints_validated"
    ] is True

    s7 = result["deliverable_s7"]
    s8 = result["report_s8"]

    assert len(s7["sections"]) == 5
    assert len(s8["sections"]) == 10

    assert s7["ds3_document_context"] == (
        s8["ds3_document_context"]
    )

    assert s7["ds5_salary_context"] == (
        s8["ds5_salary_context"]
    )

    assert s8["ds3_document_context"]["document_count"] == 2

    assert len(
        s8["ds5_salary_context"]["salary_assessments"]
    ) == 9

    assert inputs == snapshot


def test_enriched_request_reaches_real_engine(
    live_inputs, monkeypatch
):
    """Verify that only mapped DS2 legal sources enrich DS4."""

    inputs, manifest, reviews, response = live_inputs

    original_engine = orchestration.analyze_case_v1

    received = []

    def observed_engine(request, **kwargs):

        received.append(deepcopy(request))

        return original_engine(request, **kwargs)

    monkeypatch.setattr(
        orchestration,
        "analyze_case_v1",
        observed_engine,
    )

    make_orchestrator(
        manifest,
        reviews,
        response,
    ).run_live(**inputs)

    assert len(received) == 1

    expected = deepcopy(inputs["request"])

    expected["legal_sources"] = (
        map_ds2_to_v1_legal_sources(response)
    )

    assert received[0] == expected


def test_no_unverified_live_claim(live_inputs):
    """Distinguish provider invocation from verified LIVE execution."""

    inputs, manifest, reviews, response = live_inputs

    result = make_orchestrator(
        manifest,
        reviews,
        response,
    ).run_live(**inputs)

    assert result["ds2_retrieval_provider_invoked"] is True

    assert result["ds2_live_execution_performed"] is False

    context = result["ds2_retrieval_context"]

    assert context["real_live_execution_verified"] is False
    assert context["automatic_fallback_used"] is False

    for item in (result, context):

        assert item["official_authenticity_confirmed"] is False
        assert item["lawyer_validated"] is False
        assert item["legal_conclusion"] is None


def test_retrieval_metadata_minimization(live_inputs):
    """Do not export raw DS2 exchanges in the retrieval sidecar."""

    inputs, manifest, reviews, response = live_inputs

    result = make_orchestrator(
        manifest,
        reviews,
        response,
    ).run_live(**inputs)

    context = result["ds2_retrieval_context"]

    assert set(context) == {
        "ds2_request_id",
        "retrieval_mode_requested",
        "retrieval_mode_reported",
        "retrieval_status",
        "source_count",
        "semantic_validation",
        "automatic_fallback_used",
        "real_live_execution_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
        "legal_conclusion",
    }


@pytest.mark.parametrize(
    "scenario",
    [
        "unauthenticated_actor",
        "unauthorized_actor",
        "stale_manifest",
        "foreign_manifest",
        "missing_document",
        "missing_salary",
        "missing_all_sources",
    ],
)
def test_authorization_before_ds2(
    live_inputs, monkeypatch, scenario
):
    """Block retrieval and analysis after coverage failure."""

    inputs, manifest, reviews, response = deepcopy(
        live_inputs
    )

    if scenario == "unauthenticated_actor":
        manifest["actor_authenticated"] = False

    elif scenario == "unauthorized_actor":
        manifest["actor_authorized"] = False

    elif scenario == "stale_manifest":
        manifest["manifest_current"] = False

    elif scenario == "foreign_manifest":
        manifest["manifest"]["case_id"] = "OTHER"

    elif scenario == "missing_document":
        inputs["ds3_documents"].pop()

    elif scenario == "missing_salary":
        inputs["ds5_exchanges"].pop()

    elif scenario == "missing_all_sources":
        inputs["ds3_documents"].clear()
        inputs["ds5_exchanges"].clear()
        inputs["request"]["document_facts"] = []

    calls = []

    def forbidden_analysis(*args, **kwargs):

        calls.append("analysis")

        raise AssertionError(
            "Analysis reached despite authorization failure."
        )

    monkeypatch.setattr(
        orchestration,
        "analyze_case_v1",
        forbidden_analysis,
    )

    with pytest.raises(ValueError):

        make_orchestrator(
            manifest,
            reviews,
            response,
            calls,
        ).run_live(**inputs)

    assert calls == ["manifest"]


@pytest.mark.parametrize(
    "scenario",
    [
        "mock_response",
        "foreign_request_id",
        "invalid_contract",
        "missing_results",
        "citation_mismatch",
        "refused_response",
        "technical_error",
        "invalid_reference_date",
        "existing_legal_sources",
    ],
)
def test_invalid_ds2_blocks_analysis(
    live_inputs, monkeypatch, scenario
):
    """Never analyze after failed or invalid legal retrieval."""

    inputs, manifest, reviews, response = deepcopy(
        live_inputs
    )

    if scenario == "mock_response":
        response["mode"] = "mock"

    elif scenario == "foreign_request_id":
        response["request_id"] = "OTHER"

    elif scenario == "invalid_contract":
        response["contract_version"] = "INVALID"

    elif scenario == "missing_results":
        response["results"] = []
        response["citations"] = []

    elif scenario == "citation_mismatch":

        # Diagnose shared object references in the historical fixture.
        shared_reference = (
            response["citations"][0]
            is response["results"][0]["citation"]
        )

        print(
            "SHARED CITATION REFERENCE:",
            shared_reference,
        )

        # Preserve the original article citation.
        original_citation = deepcopy(
            response["results"][0]["citation"]
        )

        # Isolate the global citation before falsification.
        response["citations"][0] = deepcopy(
            response["citations"][0]
        )

        response["citations"][0]["source_file"] = (
            original_citation["source_file"]
            + ".tampered"
        )

        # Ensure the negative test represents a genuine mismatch.
        assert (
            response["results"][0]["citation"]
            == original_citation
        )

        assert (
            response["citations"][0]
            != response["results"][0]["citation"]
        )

        print("INDEPENDENT CITATION TAMPERING: VALID")

    elif scenario == "refused_response":

        response["status"] = "refus"
        response["results"] = []
        response["citations"] = []

        response["refus"] = {
            "code": "SOURCE_MANQUANTE",
            "message_fr": "Aucune source.",
            "message_ar": "\u0644\u0627 \u0645\u0635\u062f\u0631",
        }

        response.pop("erreur", None)

    elif scenario == "technical_error":

        response["status"] = "erreur"
        response["results"] = []
        response["citations"] = []
        response["refus"] = None

        response["erreur"] = {
            "type": "TEST_ERROR",
            "message_fr": "Erreur technique.",
            "message_ar": "\u062e\u0637\u0623",
        }

    elif scenario == "invalid_reference_date":
        inputs["ds2_request"]["reference_date"] = "INVALID"

    elif scenario == "existing_legal_sources":
        inputs["request"]["legal_sources"] = [
            {"article_id": "UNCONTROLLED"}
        ]

    calls = []

    def forbidden_analysis(*args, **kwargs):

        calls.append("analysis")

        raise AssertionError(
            "Analysis reached after invalid DS2 retrieval."
        )

    monkeypatch.setattr(
        orchestration,
        "analyze_case_v1",
        forbidden_analysis,
    )

    with pytest.raises(ValueError):

        make_orchestrator(
            manifest,
            reviews,
            response,
            calls,
        ).run_live(**inputs)

    assert "analysis" not in calls
    assert calls.count("manifest") == 1
    assert calls.count("correlation") == (
        0 if scenario == "existing_legal_sources"
        else 1
    )

    assert calls.count("authorization") == (
        0
        if scenario in (
            "invalid_reference_date",
            "existing_legal_sources",
        )
        else 1
    )

    if scenario in (
        "invalid_reference_date",
        "existing_legal_sources",
    ):
        assert calls.count("ds2") == 0
    else:
        assert calls.count("ds2") == 1


@pytest.mark.parametrize(
    "field",
    ["case_id", "request_id", "lang", "document_facts"],
)
def test_reject_unauthorized_enrichment(
    live_inputs, monkeypatch, field
):
    """Reject unexpected modifications of the prepared DS4 request."""

    inputs, manifest, reviews, response = deepcopy(
        live_inputs
    )

    original = orchestration.prepare_e2e_ds2_sources

    def defective_preparation(**kwargs):

        prepared = original(**kwargs)

        request = prepared["prepared_request"]

        if field == "document_facts":
            request[field] = []

        elif field == "lang":
            request[field] = (
                "ar" if request.get(field) == "fr" else "fr"
            )

        else:
            request[field] = "OTHER"

        return prepared

    monkeypatch.setattr(
        orchestration,
        "prepare_e2e_ds2_sources",
        defective_preparation,
    )

    with pytest.raises(ValueError):

        make_orchestrator(
            manifest,
            reviews,
            response,
        ).run_live(**inputs)


def test_missing_retrieval_provider(live_inputs):
    """Require trusted application configuration for run_live."""

    inputs, manifest, reviews, _ = live_inputs

    calls = []

    def manifest_provider(**scope):

        calls.append(True)

        return deepcopy(manifest)

    orchestrator = StrictDS4E2EOrchestrator(
        manifest_provider=manifest_provider,
        review_verifier=make_reference_backend(reviews),
    )

    with pytest.raises(
        ValueError,
        match="Configured DS2 retrieval provider required",
    ):
        orchestrator.run_live(**inputs)

    assert calls == []


def test_invalid_retrieval_provider_configuration(live_inputs):
    """Reject invalid provider configuration."""

    _, manifest, reviews, _ = live_inputs

    with pytest.raises(ValueError):

        StrictDS4E2EOrchestrator(
            manifest_provider=lambda **scope: deepcopy(manifest),
            review_verifier=make_reference_backend(reviews),
            retrieval_provider=True,
        )


def test_source_snapshot_isolation(live_inputs):
    """Preserve the authorized snapshot during retrieval."""

    inputs, manifest, reviews, response = deepcopy(
        live_inputs
    )

    def mutating_retrieval(request, *, live):

        inputs["ds3_documents"].clear()
        inputs["ds5_exchanges"].clear()

        inputs["request"]["document_facts"].clear()

        request["query"] = "MODIFIED"

        return deepcopy(response)

    orchestrator = StrictDS4E2EOrchestrator(
        ds2_authorization_provider=make_ds2_authorization_provider(manifest),
        correlation_provider=make_correlation_provider(manifest),
        manifest_provider=lambda **scope: deepcopy(manifest),
        review_verifier=make_reference_backend(reviews),
        retrieval_provider=mutating_retrieval,
    )

    result = orchestrator.run_live(**inputs)

    assert result["coverage_summary"] == {
        "ds3_document_count": 2,
        "ds5_exchange_count": 9,
    }


def test_output_isolation(live_inputs):
    """Protect all original inputs and provider records."""

    inputs, manifest, reviews, response = live_inputs

    snapshot = deepcopy(live_inputs)

    result = make_orchestrator(
        manifest,
        reviews,
        response,
    ).run_live(**inputs)

    result["ds2_retrieval_context"][
        "semantic_validation"
    ].clear()

    result["report_s8"]["ds3_document_context"][
        "documents"
    ].clear()

    assert live_inputs == snapshot

    assert result["deliverable_s7"][
        "ds3_document_context"
    ]["document_count"] == 2


def test_no_automatic_fallback(live_inputs, monkeypatch):
    """Block failed retrieval without retry or mock fallback."""

    inputs, manifest, reviews, _ = live_inputs

    calls = []

    def failing_retrieval(request, *, live):

        calls.append(live)

        raise RuntimeError("DS2 unavailable.")

    def forbidden_analysis(*args, **kwargs):

        raise AssertionError(
            "Analysis reached despite DS2 failure."
        )

    monkeypatch.setattr(
        orchestration,
        "analyze_case_v1",
        forbidden_analysis,
    )

    orchestrator = StrictDS4E2EOrchestrator(
        ds2_authorization_provider=make_ds2_authorization_provider(manifest),
        correlation_provider=make_correlation_provider(manifest),
        manifest_provider=lambda **scope: deepcopy(manifest),
        review_verifier=make_reference_backend(reviews),
        retrieval_provider=failing_retrieval,
    )

    with pytest.raises(ValueError):
        orchestrator.run_live(**inputs)

    assert calls == [True]
