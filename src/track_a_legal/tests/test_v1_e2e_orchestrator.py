"""Permanent qualification of the strict DS4 E2E orchestrator."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_ds2_ds3_v1_pipeline import (
    pipeline_inputs,
)
from src.track_a_legal.tests.test_v1_ds3_legal_context import (
    context_inputs,
)
from src.track_a_legal.tests.test_v1_ds3_multi_document_context import (
    multi_context_inputs,
)
from src.track_a_legal.tests.test_v1_ds3_multi_reviewed_context import (
    multi_reviewed_inputs,
    make_reference_backend,
)
from src.track_a_legal.tests.test_v1_ds3_mixed_document_context import (
    mixed_inputs,
)
from src.track_a_legal.tests.test_v1_ds5_s7_s8_integration import (
    REQUESTS,
    RESPONSE_MAP,
)
from src.track_a_legal.v1_e2e_orchestrator import (
    StrictDS4E2EOrchestrator,
)

import src.track_a_legal.v1_e2e_orchestrator as orchestrator_module



from src.track_a_legal.v1_e2e_salary_correlation import (
    validate_salary_correlation,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


class ReferenceManifestDecision(dict):
    """Keep test correlation references outside the shared payload."""


def attach_correlation_reference(inputs, provider_decision):
    """Build an independent reference before any test mutation."""

    request = inputs["request"]

    manifest = {
        "correlation_version": "ds4_salary_correlation.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "associations": [
            {
                "ds5_request_id": exchange["request"]["request_id"],
                "association_mode": "independent_simulation",
                "subject_id": None,
                "document_ids": [],
            }
            for exchange in inputs["ds5_exchanges"]
        ],
    }

    correlation = validate_salary_correlation(
        request=request,
        ds3_documents=inputs["ds3_documents"],
        ds5_exchanges=inputs["ds5_exchanges"],
        correlation_manifest=manifest,
    )

    result = ReferenceManifestDecision(
        deepcopy(provider_decision)
    )

    result.correlation_decision = {
        "provider_response_version": (
            "ds4_salary_correlation_provider.v1"
        ),
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "associations_current": True,
        "correlation_manifest": deepcopy(manifest),
        "expected_correlation_sha256": canonical_fingerprint(
            correlation
        ),
    }

    return result


def make_correlation_provider(provider_decision, calls=None):
    """Return a fixed test-only independent reference."""

    reference = deepcopy(
        provider_decision.correlation_decision
    )

    def provider(**scope):

        assert scope == {
            "case_id": reference["case_id"],
            "request_id": reference["request_id"],
        }

        if calls is not None:
            calls.append("correlation")

        return deepcopy(reference)

    return provider


@pytest.fixture
def e2e_inputs(mixed_inputs):
    """Prepare DS3, DS5 and an independent coverage reference."""

    args, decisions = deepcopy(mixed_inputs)

    request = args["request"]

    exchanges = [
        {
            "case_id": request["case_id"],
            "request": deepcopy(salary_request),
            "response": deepcopy(
                RESPONSE_MAP[salary_request["request_id"]]
            ),
        }
        for salary_request in REQUESTS
    ]

    assert len(exchanges) == 9

    inputs = {
        "request": request,
        "ds3_documents": args["documents"],
        "ds5_exchanges": exchanges,
    }

    # Store the expected reference before any test mutation.
    manifest = {
        "manifest_version": "ds4_e2e_coverage.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "expected_ds3_document_ids": [
            document["response"]["document_id"]
            for document in args["documents"]
        ],
        "expected_ds5_request_ids": [
            exchange["request"]["request_id"]
            for exchange in exchanges
        ],
    }

    provider_decision = {
        "provider_response_version": (
            "ds4_e2e_manifest_provider.v1"
        ),
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "manifest_current": True,
        "manifest": manifest,
    }

    provider_decision = attach_correlation_reference(
        inputs,
        provider_decision,
    )

    return inputs, provider_decision, decisions


def make_provider(decision, calls=None):
    """Return an independently stored simulated backend decision."""

    def provider(**scope):

        if calls is not None:
            calls.append(deepcopy(scope))

        return deepcopy(decision)

    return provider


def make_orchestrator(provider_decision, review_decisions):
    """Configure test-only trusted dependencies."""

    return StrictDS4E2EOrchestrator(
        correlation_provider=make_correlation_provider(provider_decision),
        manifest_provider=make_provider(provider_decision),
        review_verifier=make_reference_backend(
            review_decisions
        ),
    )


def test_complete_prepared_e2e_pipeline(e2e_inputs):
    """Execute the genuine DS4 engine and both report generators."""

    inputs, provider_decision, reviews = e2e_inputs

    snapshot = deepcopy(inputs)

    manifest_calls = []
    review_calls = []

    orchestrator = StrictDS4E2EOrchestrator(
        correlation_provider=make_correlation_provider(provider_decision),
        manifest_provider=make_provider(
            provider_decision,
            manifest_calls,
        ),
        review_verifier=make_reference_backend(
            reviews,
            review_calls,
        ),
    )

    result = orchestrator.run(**inputs)

    assert result["pipeline_version"] == "ds4_strict_e2e.v1"
    assert result["execution_scope"] == "prepared_inputs"
    assert result["pipeline_status"] == "preparatory"
    assert result["coverage_validated"] is True

    assert result["case_id"] == inputs["request"]["case_id"]
    assert result["request_id"] == inputs["request"]["request_id"]

    assert result["coverage_summary"] == {
        "ds3_document_count": 2,
        "ds5_exchange_count": 9,
    }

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

    projection = s8["ds3_document_context"]

    assert projection["review_mode"] == "mixed"
    assert projection["original_fact_count"] == 6
    assert projection["confirmed_fact_count"] == 1
    assert projection["unconfirmed_fact_count"] == 3
    assert projection["unselected_fact_count"] == 2

    assert len(
        s8["ds5_salary_context"]["salary_assessments"]
    ) == 9

    assert manifest_calls == [{
        "case_id": inputs["request"]["case_id"],
        "request_id": inputs["request"]["request_id"],
    }]

    # Preflight, S7 and S8 independently verify the same review.
    assert len(review_calls) == 3
    assert all(
        call == review_calls[0]
        for call in review_calls
    )

    assert inputs == snapshot


@pytest.mark.parametrize(
    "mode",
    ["empty", "documents_only", "salary_only"],
)
def test_explicit_source_modes(e2e_inputs, mode):
    """Require explicit contexts even when no source is expected."""

    inputs, provider_decision, reviews = deepcopy(e2e_inputs)

    manifest = provider_decision["manifest"]

    if mode in ("empty", "salary_only"):

        inputs["ds3_documents"] = []
        inputs["request"]["document_facts"] = []
        manifest["expected_ds3_document_ids"] = []

    if mode in ("empty", "documents_only"):

        inputs["ds5_exchanges"] = []
        manifest["expected_ds5_request_ids"] = []

    orchestrator = make_orchestrator(
        provider_decision,
        reviews,
    )

    result = orchestrator.run(**inputs)

    for report in (
        result["deliverable_s7"],
        result["report_s8"],
    ):

        assert "ds3_document_context" in report
        assert "ds5_salary_context" in report

        assert report["ds3_document_context"][
            "document_count"
        ] == len(inputs["ds3_documents"])

        assert len(
            report["ds5_salary_context"]["salary_assessments"]
        ) == len(inputs["ds5_exchanges"])


def test_e2e_legal_safety(e2e_inputs):
    """Preserve preparatory status without claiming LIVE execution."""

    inputs, provider_decision, reviews = e2e_inputs

    result = make_orchestrator(
        provider_decision,
        reviews,
    ).run(**inputs)

    assert result["ds2_live_execution_performed"] is False

    for context in (
        result,
        result["deliverable_s7"],
        result["report_s8"],
    ):

        assert context["official_authenticity_confirmed"] is False \
            if "official_authenticity_confirmed" in context else True

        assert context["lawyer_validated"] is False
        assert context["legal_conclusion"] is None


@pytest.mark.parametrize(
    "scenario,error",
    [
        ("missing_document", "Missing expected DS3 documents"),
        ("missing_salary", "Missing expected DS5 exchanges"),
        ("omitted_document_and_facts", "Missing expected DS3 documents"),
        ("omitted_all_sources", "Missing expected DS3 documents"),
        ("duplicate_document", "Duplicate supplied DS3 document"),
        ("duplicate_salary", "Duplicate supplied DS5 request"),
        ("unauthorized_manifest", "Coverage manifest trust check failed"),
        ("stale_manifest", "Coverage manifest trust check failed"),
        ("foreign_manifest", "E2E manifest case_id mismatch"),
        ("foreign_document", "E2E DS3 case_id mismatch"),
        ("foreign_salary", "E2E DS5 case_id mismatch"),
        ("unexpected_document", "Unexpected DS3 documents"),
        ("unexpected_salary", "Unexpected DS5 exchanges"),
    ],
)
def test_reject_before_legal_analysis(
    e2e_inputs, monkeypatch, scenario, error
):
    """Never execute legal analysis after a coverage failure."""

    inputs, provider_decision, reviews = deepcopy(e2e_inputs)

    documents = inputs["ds3_documents"]
    exchanges = inputs["ds5_exchanges"]

    if scenario == "missing_document":
        documents.pop()

    elif scenario == "missing_salary":
        exchanges.pop()

    elif scenario == "omitted_document_and_facts":

        removed = documents.pop()
        document_id = removed["response"]["document_id"]

        inputs["request"]["document_facts"] = [
            fact
            for fact in inputs["request"]["document_facts"]
            if fact["document_id"] != document_id
        ]

    elif scenario == "omitted_all_sources":

        documents.clear()
        exchanges.clear()
        inputs["request"]["document_facts"] = []

    elif scenario == "duplicate_document":
        documents.append(deepcopy(documents[0]))

    elif scenario == "duplicate_salary":
        exchanges.append(deepcopy(exchanges[0]))

    elif scenario == "unauthorized_manifest":
        provider_decision["actor_authorized"] = False

    elif scenario == "stale_manifest":
        provider_decision["manifest_current"] = False

    elif scenario == "foreign_manifest":
        provider_decision["manifest"]["case_id"] = "OTHER"

    elif scenario == "foreign_document":
        documents[0]["response"]["case_id"] = "OTHER"

    elif scenario == "foreign_salary":
        exchanges[0]["case_id"] = "OTHER"

    elif scenario == "unexpected_document":

        extra = deepcopy(documents[0])
        extra["response"]["document_id"] = "UNEXPECTED-DOC"
        documents.append(extra)

    elif scenario == "unexpected_salary":

        extra = deepcopy(exchanges[0])
        extra["request"]["request_id"] = "UNEXPECTED-SALARY"
        extra["response"]["request_id"] = "UNEXPECTED-SALARY"
        exchanges.append(extra)

    calls = []

    def forbidden_analysis(*args, **kwargs):

        calls.append(True)

        raise AssertionError(
            "Legal analysis reached despite coverage failure."
        )

    monkeypatch.setattr(
        orchestrator_module,
        "analyze_case_v1",
        forbidden_analysis,
    )

    with pytest.raises(ValueError, match=error):

        make_orchestrator(
            provider_decision,
            reviews,
        ).run(**inputs)

    assert calls == []


@pytest.mark.parametrize(
    "scenario",
    [
        "missing_review_verifier",
        "review_denied",
        "expired_review",
        "replay_rejected",
        "modified_documentary_fact",
        "modified_documentary_source",
        "invalid_salary_contract",
    ],
)
def test_reject_invalid_business_sources(
    e2e_inputs, scenario
):
    """Require more than identifier coverage for source acceptance."""

    inputs, provider_decision, reviews = deepcopy(e2e_inputs)

    reviewed = inputs["ds3_documents"][0]
    review_id = reviewed["review_scope"]["review_id"]

    verifier = make_reference_backend(reviews)

    if scenario == "missing_review_verifier":
        verifier = None

    elif scenario == "review_denied":
        reviews[review_id]["verified"] = False

    elif scenario == "expired_review":
        reviews[review_id]["session_valid"] = False

    elif scenario == "replay_rejected":
        reviews[review_id]["replay_policy_satisfied"] = False

    elif scenario == "modified_documentary_fact":

        fact = next(
            fact
            for fact in inputs["request"]["document_facts"]
            if fact["user_confirmed"] is True
        )

        fact["value"] = "999999.000"

    elif scenario == "modified_documentary_source":
        reviewed["response"]["citations"][0]["page"] += 1

    elif scenario == "invalid_salary_contract":

        inputs["ds5_exchanges"][0]["response"][
            "contract_version"
        ] = "INVALID"

    orchestrator = StrictDS4E2EOrchestrator(
        correlation_provider=make_correlation_provider(provider_decision),
        manifest_provider=make_provider(provider_decision),
        review_verifier=verifier,
    )

    with pytest.raises(ValueError):
        orchestrator.run(**inputs)


@pytest.mark.parametrize(
    "field",
    ["ds3_document_context", "ds5_salary_context"],
)
def test_mandatory_report_contexts(
    e2e_inputs, monkeypatch, field
):
    """Reject an omitted context even if a generator is defective."""

    inputs, provider_decision, reviews = e2e_inputs

    original = orchestrator_module.generate_legal_report_s8

    def defective_report(*args, **kwargs):

        report = original(*args, **kwargs)
        report.pop(field)

        return report

    monkeypatch.setattr(
        orchestrator_module,
        "generate_legal_report_s8",
        defective_report,
    )

    with pytest.raises(ValueError, match=(r"^Prevalidated documentary projection integrity mismatch\.$" if field == "ds3_document_context" else r"^Missing mandatory S8 salary context\.$")):

        make_orchestrator(
            provider_decision,
            reviews,
        ).run(**inputs)


def test_source_snapshot_isolation(e2e_inputs):
    """Keep one source snapshot despite external input mutation."""

    inputs, provider_decision, reviews = deepcopy(e2e_inputs)

    def mutating_provider(**scope):

        inputs["ds3_documents"].clear()
        inputs["ds5_exchanges"].clear()

        return deepcopy(provider_decision)

    orchestrator = StrictDS4E2EOrchestrator(
        correlation_provider=make_correlation_provider(provider_decision),
        manifest_provider=mutating_provider,
        review_verifier=make_reference_backend(reviews),
    )

    result = orchestrator.run(**inputs)

    assert result["coverage_summary"] == {
        "ds3_document_count": 2,
        "ds5_exchange_count": 9,
    }

    assert inputs["ds3_documents"] == []
    assert inputs["ds5_exchanges"] == []


def test_output_isolation(e2e_inputs):
    """Keep reports, original inputs and backend records independent."""

    inputs, provider_decision, reviews = e2e_inputs

    snapshot = deepcopy(inputs)
    manifest_snapshot = deepcopy(provider_decision)
    reviews_snapshot = deepcopy(reviews)

    result = make_orchestrator(
        provider_decision,
        reviews,
    ).run(**inputs)

    s7_snapshot = deepcopy(result["deliverable_s7"])

    result["report_s8"]["ds3_document_context"][
        "documents"
    ].clear()

    assert result["deliverable_s7"] == s7_snapshot
    assert inputs == snapshot
    assert provider_decision == manifest_snapshot
    assert reviews == reviews_snapshot


@pytest.mark.parametrize("provider", [None, True])
def test_missing_trusted_provider(provider):
    """Reject orchestrator construction without a trusted provider."""

    with pytest.raises(ValueError):

        StrictDS4E2EOrchestrator(
            manifest_provider=provider
        )


def test_invalid_review_verifier(e2e_inputs):
    """Reject invalid trust dependency configuration."""

    _, provider_decision, _ = e2e_inputs

    with pytest.raises(ValueError):

        StrictDS4E2EOrchestrator(
            manifest_provider=make_provider(provider_decision),
            review_verifier=True,
        )
