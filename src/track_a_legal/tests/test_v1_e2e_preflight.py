"""Permanent qualification of the E2E business preflight."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_v1_e2e_orchestrator import (
    e2e_inputs,
    mixed_inputs,
    multi_reviewed_inputs,
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
    make_reference_backend,
)

from src.track_a_legal.v1_e2e_preflight import (
    validate_e2e_preflight,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)

import src.track_a_legal.v1_e2e_preflight as preflight


@pytest.fixture
def preflight_inputs(e2e_inputs):
    """Reuse the already qualified DS3 and DS5 exchanges."""

    inputs, _, decisions = deepcopy(e2e_inputs)

    return inputs, decisions


def validate(inputs, decisions):
    """Execute preflight with a simulated trusted verifier."""

    return validate_e2e_preflight(
        **inputs,
        review_verifier=make_reference_backend(decisions),
    )


def test_complete_business_preflight(preflight_inputs):
    """Validate the complete documentary and salary context."""

    inputs, decisions = preflight_inputs

    snapshot = deepcopy(inputs)

    result = validate(inputs, decisions)

    assert result["preflight_version"] == (
        "ds4_e2e_preflight.v1"
    )

    assert result["preflight_validated"] is True

    assert result["case_id"] == inputs["request"]["case_id"]

    assert result["request_id"] == (
        inputs["request"]["request_id"]
    )

    assert result["ds3_document_count"] == 2
    assert result["ds5_exchange_count"] == 9
    assert result["documentary_fact_count"] == 4

    assert result["confirmed_fact_count"] == 1
    assert result["unconfirmed_fact_count"] == 3

    assert result["source_fingerprint"] == (
        canonical_fingerprint(inputs)
    )

    assert inputs == snapshot


def test_preflight_legal_safety(preflight_inputs):
    """Never claim legal analysis or official authentication."""

    inputs, decisions = preflight_inputs

    result = validate(inputs, decisions)

    for field in (
        "legal_analysis_executed",
        "official_authenticity_confirmed",
        "lawyer_validated",
    ):
        assert result[field] is False

    assert result["legal_conclusion"] is None


def test_preflight_fingerprints(preflight_inputs):
    """Produce deterministic internal fingerprints."""

    inputs, decisions = preflight_inputs

    first = validate(inputs, decisions)
    second = validate(inputs, decisions)

    assert first == second

    for field in (
        "source_fingerprint",
        "documentary_context_sha256",
        "salary_context_sha256",
        "documentary_assessments_sha256",
    ):
        assert len(first[field]) == 64

        int(first[field], 16)


@pytest.mark.parametrize(
    "mode",
    ["empty", "documents_only", "salary_only"],
)
def test_explicit_source_modes(preflight_inputs, mode):
    """Support explicit empty collections without inventing data."""

    inputs, decisions = deepcopy(preflight_inputs)

    if mode in ("empty", "salary_only"):

        inputs["ds3_documents"] = []
        inputs["request"]["document_facts"] = []

    if mode in ("empty", "documents_only"):

        inputs["ds5_exchanges"] = []

    result = validate(inputs, decisions)

    assert result["preflight_validated"] is True

    assert result["ds3_document_count"] == len(
        inputs["ds3_documents"]
    )

    assert result["ds5_exchange_count"] == len(
        inputs["ds5_exchanges"]
    )


@pytest.mark.parametrize(
    "scenario",
    [
        "invalid_request",
        "invalid_documents",
        "invalid_exchanges",
        "missing_case_id",
        "missing_request_id",
        "wrong_contract",
        "invalid_document_facts",
        "unknown_subject",
        "foreign_document",
        "foreign_salary",
        "duplicate_document",
        "duplicate_salary",
        "omitted_document",
        "omitted_fact",
        "modified_fact",
        "false_confirmation",
        "unknown_evidence",
        "invalid_salary_contract",
        "salary_request_mismatch",
    ],
)
def test_reject_invalid_business_sources(
    preflight_inputs, scenario
):
    """Reject malformed or inconsistent business inputs."""

    inputs, decisions = deepcopy(preflight_inputs)

    request = inputs["request"]
    documents = inputs["ds3_documents"]
    exchanges = inputs["ds5_exchanges"]

    if scenario == "invalid_request":
        inputs["request"] = []

    elif scenario == "invalid_documents":
        inputs["ds3_documents"] = None

    elif scenario == "invalid_exchanges":
        inputs["ds5_exchanges"] = None

    elif scenario == "missing_case_id":
        request.pop("case_id")

    elif scenario == "missing_request_id":
        request.pop("request_id")

    elif scenario == "wrong_contract":
        request["contract_version"] = "INVALID"

    elif scenario == "invalid_document_facts":
        request["document_facts"] = {}

    elif scenario == "unknown_subject":
        documents[0]["subject_id"] = "UNKNOWN"

    elif scenario == "foreign_document":
        documents[0]["response"]["case_id"] = "OTHER"

    elif scenario == "foreign_salary":
        exchanges[0]["case_id"] = "OTHER"

    elif scenario == "duplicate_document":
        documents.append(deepcopy(documents[0]))

    elif scenario == "duplicate_salary":
        exchanges.append(deepcopy(exchanges[0]))

    elif scenario == "omitted_document":
        documents.pop()

    elif scenario == "omitted_fact":
        request["document_facts"].pop()

    elif scenario == "modified_fact":
        request["document_facts"][0]["value"] = (
            "999999.000"
        )

    elif scenario == "false_confirmation":

        fact = next(
            item
            for item in request["document_facts"]
            if item["user_confirmed"] is False
        )

        fact["user_confirmed"] = True

    elif scenario == "unknown_evidence":

        request["document_facts"][0]["evidence_id"] = (
            "UNKNOWN"
        )

    elif scenario == "invalid_salary_contract":

        exchanges[0]["response"]["contract_version"] = (
            "INVALID"
        )

    elif scenario == "salary_request_mismatch":

        exchanges[0]["response"]["request_id"] = (
            "OTHER"
        )

    snapshot = deepcopy(inputs)

    with pytest.raises(ValueError):
        validate(inputs, decisions)

    assert inputs == snapshot


@pytest.mark.parametrize(
    "scenario",
    [
        "missing_verifier",
        "invalid_verifier",
        "review_denied",
        "reviewer_unauthenticated",
        "reviewer_unauthorized",
        "expired_review",
        "replay_rejected",
        "binding_mismatch",
    ],
)
def test_reject_untrusted_review(
    preflight_inputs, scenario
):
    """Never accept unverified human confirmation."""

    inputs, decisions = deepcopy(preflight_inputs)

    reviewed = next(
        document
        for document in inputs["ds3_documents"]
        if document["review_mode"] == "reviewed"
    )

    review_id = reviewed["review_scope"]["review_id"]

    decision = decisions[review_id]

    verifier = make_reference_backend(decisions)

    if scenario == "missing_verifier":
        verifier = None

    elif scenario == "invalid_verifier":
        verifier = True

    elif scenario == "review_denied":
        decision["verified"] = False

    elif scenario == "reviewer_unauthenticated":
        decision["reviewer_authenticated"] = False

    elif scenario == "reviewer_unauthorized":
        decision["reviewer_authorized"] = False

    elif scenario == "expired_review":
        decision["session_valid"] = False

    elif scenario == "replay_rejected":
        decision["replay_policy_satisfied"] = False

    elif scenario == "binding_mismatch":
        decision["binding_sha256"] = "0" * 64

    with pytest.raises(ValueError):

        validate_e2e_preflight(
            **inputs,
            review_verifier=verifier,
        )


def test_invalid_salary_blocks_review_verification(
    preflight_inputs
):
    """Reject salary defects before consulting the review backend."""

    inputs, decisions = deepcopy(preflight_inputs)

    inputs["ds5_exchanges"][0]["response"][
        "contract_version"
    ] = "INVALID"

    calls = []

    def forbidden_verifier(binding):

        calls.append(True)

        raise AssertionError(
            "Review verifier reached after invalid salary input."
        )

    with pytest.raises(ValueError):

        validate_e2e_preflight(
            **inputs,
            review_verifier=forbidden_verifier,
        )

    assert calls == []


@pytest.mark.parametrize(
    "target,field,value",
    [
        (
            "documentary",
            "case_id",
            "OTHER",
        ),
        (
            "documentary",
            "request_id",
            "OTHER",
        ),
        (
            "documentary",
            "document_count",
            999,
        ),
        (
            "salary",
            "case_id",
            "OTHER",
        ),
        (
            "salary",
            "salary_assessments",
            [],
        ),
    ],
)
def test_reject_defective_context_builder(
    preflight_inputs, monkeypatch, target, field, value
):
    """Reject unexpected builder scope or coverage defects."""

    inputs, decisions = deepcopy(preflight_inputs)

    name = (
        "build_ds3_mixed_document_context"
        if target == "documentary"
        else "build_ds5_legal_context"
    )

    original = getattr(preflight, name)

    def defective_builder(*args, **kwargs):

        result = original(*args, **kwargs)

        result[field] = value

        return result

    monkeypatch.setattr(
        preflight,
        name,
        defective_builder,
    )

    with pytest.raises(ValueError):
        validate(inputs, decisions)


def test_detect_internal_source_mutation(
    preflight_inputs, monkeypatch
):
    """Detect unexpected mutation by a context builder."""

    inputs, decisions = deepcopy(preflight_inputs)

    original = preflight.build_ds5_legal_context

    def mutating_builder(case_id, exchanges):

        result = original(case_id, exchanges)

        exchanges[0]["case_id"] = "MUTATED"

        return result

    monkeypatch.setattr(
        preflight,
        "build_ds5_legal_context",
        mutating_builder,
    )

    with pytest.raises(
        ValueError,
        match="Preflight source mutation detected",
    ):
        validate(inputs, decisions)


def test_input_and_output_isolation(preflight_inputs):
    """Keep original inputs and backend records independent."""

    inputs, decisions = preflight_inputs

    snapshot = deepcopy(preflight_inputs)

    result = validate(inputs, decisions)

    result["source_fingerprint"] = "MODIFIED"

    result["confirmed_fact_count"] = 999

    assert preflight_inputs == snapshot


def test_no_legal_engine_execution(
    preflight_inputs, monkeypatch
):
    """Preflight must not invoke the legal reasoning engine."""

    import src.track_a_legal.v1_case_analysis as engine

    inputs, decisions = preflight_inputs

    calls = []

    def forbidden_analysis(*args, **kwargs):

        calls.append(True)

        raise AssertionError(
            "Legal engine reached during preflight."
        )

    monkeypatch.setattr(
        engine,
        "analyze_case_v1",
        forbidden_analysis,
    )

    result = validate(inputs, decisions)

    assert result["legal_analysis_executed"] is False
    assert calls == []
