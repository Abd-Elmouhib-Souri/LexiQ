"""Permanent qualification of the safe E2E execution boundary."""

from copy import deepcopy
import json

import pytest

from src.track_a_legal.v1_e2e_safe_execution import (
    execute_e2e_safely,
    ManifestTrustError,
    ReviewTrustError,
    E2EPreflightError,
    SalaryCorrelationTrustError,
    DS2AuthorizationError,
    DS2RetrievalError,
)

from src.track_a_legal.v1_e2e_orchestrator import (
    StrictDS4E2EOrchestrator,
)

from src.track_a_legal.tests.test_v1_e2e_salary_correlation_integration import (
    linked_e2e_inputs,
    live_inputs,
    retrieval_inputs,
    e2e_inputs,
    mixed_inputs,
    multi_reviewed_inputs,
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
    make_pipeline,
)


# Synthetic sensitive data used exclusively for privacy tests.
SENSITIVE_MARKER = (
    "PRIVATE_TEST_PERSON_DOCUMENT_TOKEN_SHA256"
)


def make_arguments(mode):
    """Build minimal arguments for isolated boundary tests."""

    arguments = {
        "request": {"synthetic": SENSITIVE_MARKER},
        "ds3_documents": [],
        "ds5_exchanges": [],
    }

    if mode == "live":

        arguments["ds2_request"] = {}

    return arguments


def make_stub():
    """Build a real orchestrator with a test-only dependency."""

    return StrictDS4E2EOrchestrator(
        manifest_provider=lambda **scope: {},
    )


def assert_safe_failure(result, expected_code):
    """Require a minimized, legally neutral failure response."""

    assert result["execution_version"] == (
        "ds4_safe_e2e_execution.v1"
    )

    assert result["execution_status"] == "blocked"

    assert result["result"] is None

    assert result["error"]["code"] == expected_code

    assert result["error"]["automatic_retry_allowed"] is False

    assert result["error"]["manual_resolution_required"] is True

    assert result["partial_result_returned"] is False

    assert result["automatic_fallback_used"] is False

    assert result["official_authenticity_confirmed"] is False

    assert result["lawyer_validated"] is False

    assert result["legal_conclusion"] is None

    assert result["salary_debt"] is None

    assert set(result["error"]) == {
        "code",
        "message",
        "automatic_retry_allowed",
        "manual_resolution_required",
    }

    # Never expose original exception text or private inputs.
    serialized = json.dumps(result)

    assert SENSITIVE_MARKER not in serialized

    assert "Traceback" not in serialized


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize(
    "exception_type,expected_code",
    [
        (ManifestTrustError, "COVERAGE_TRUST_FAILED"),
        (ReviewTrustError, "DOCUMENT_REVIEW_FAILED"),
        (E2EPreflightError, "BUSINESS_PREFLIGHT_FAILED"),
        (
            SalaryCorrelationTrustError,
            "SALARY_CORRELATION_FAILED",
        ),
        (DS2AuthorizationError, "DS2_AUTHORIZATION_FAILED"),
        (DS2RetrievalError, "DS2_RETRIEVAL_FAILED"),
        (ValueError, "VALIDATION_FAILED"),
        (RuntimeError, "INTERNAL_EXECUTION_FAILED"),
        (TypeError, "INTERNAL_EXECUTION_FAILED"),
        (KeyError, "INTERNAL_EXECUTION_FAILED"),
    ],
)
def test_error_classification_and_privacy(
    monkeypatch,
    mode,
    exception_type,
    expected_code,
):
    """Classify errors without disclosing original messages."""

    orchestrator = make_stub()

    calls = []

    def fail(**kwargs):

        calls.append(mode)

        # Mutate isolated arguments before raising.
        kwargs["request"]["synthetic"] = "MODIFIED"

        raise exception_type(SENSITIVE_MARKER)

    def forbidden_fallback(**kwargs):

        calls.append("fallback")

        raise AssertionError("Unexpected fallback.")

    selected = (
        "run" if mode == "prepared" else "run_live"
    )

    fallback = (
        "run_live" if mode == "prepared" else "run"
    )

    monkeypatch.setattr(orchestrator, selected, fail)

    monkeypatch.setattr(
        orchestrator,
        fallback,
        forbidden_fallback,
    )

    arguments = make_arguments(mode)

    snapshot = deepcopy(arguments)

    result = execute_e2e_safely(
        orchestrator=orchestrator,
        mode=mode,
        arguments=arguments,
    )

    assert_safe_failure(result, expected_code)

    assert calls == [mode]

    assert arguments == snapshot


@pytest.mark.parametrize(
    "mode",
    [None, "", "invalid", SENSITIVE_MARKER],
)
def test_invalid_mode(mode):
    """Do not reflect untrusted execution modes."""

    result = execute_e2e_safely(
        orchestrator=make_stub(),
        mode=mode,
        arguments={},
    )

    assert_safe_failure(result, "VALIDATION_FAILED")

    assert result["execution_mode"] == "unknown"


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize(
    "scenario",
    [
        "invalid_orchestrator",
        "invalid_arguments",
        "missing_argument",
        "unexpected_argument",
    ],
)
def test_invalid_execution_configuration(
    monkeypatch, mode, scenario
):
    """Reject malformed configuration before invoking the pipeline."""

    orchestrator = make_stub()

    arguments = make_arguments(mode)

    calls = []

    def forbidden(**kwargs):

        calls.append("execution")

        raise AssertionError("Unexpected execution.")

    monkeypatch.setattr(orchestrator, "run", forbidden)

    monkeypatch.setattr(
        orchestrator, "run_live", forbidden
    )

    if scenario == "invalid_orchestrator":

        orchestrator = object()

    elif scenario == "invalid_arguments":

        arguments = [SENSITIVE_MARKER]

    elif scenario == "missing_argument":

        arguments.pop("request")

    elif scenario == "unexpected_argument":

        arguments[SENSITIVE_MARKER] = True

    result = execute_e2e_safely(
        orchestrator=orchestrator,
        mode=mode,
        arguments=arguments,
    )

    assert_safe_failure(result, "VALIDATION_FAILED")

    assert calls == []


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize(
    "scenario",
    [
        "not_an_object",
        "invalid_version",
        "invalid_status",
        "lawyer_validated",
        "automatic_legal_conclusion",
        "missing_legal_conclusion",
    ],
)
def test_invalid_pipeline_result(
    monkeypatch, mode, scenario
):
    """Reject defective results rather than expose partial data."""

    orchestrator = make_stub()

    def defective(**kwargs):

        result = {
            "pipeline_version": "ds4_strict_e2e.v1",
            "pipeline_status": "preparatory",
            "lawyer_validated": False,
            "legal_conclusion": None,
            "synthetic_private_data": SENSITIVE_MARKER,
        }

        if scenario == "not_an_object":

            return [SENSITIVE_MARKER]

        elif scenario == "invalid_version":

            result["pipeline_version"] = "INVALID"

        elif scenario == "invalid_status":

            result["pipeline_status"] = "INVALID"

        elif scenario == "lawyer_validated":

            result["lawyer_validated"] = True

        elif scenario == "automatic_legal_conclusion":

            result["legal_conclusion"] = SENSITIVE_MARKER

        elif scenario == "missing_legal_conclusion":

            result.pop("legal_conclusion")

        return result

    monkeypatch.setattr(
        orchestrator,
        "run" if mode == "prepared" else "run_live",
        defective,
    )

    result = execute_e2e_safely(
        orchestrator=orchestrator,
        mode=mode,
        arguments=make_arguments(mode),
    )

    assert_safe_failure(result, "VALIDATION_FAILED")


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_real_safe_execution(linked_e2e_inputs, mode):
    """Qualify successful execution using the actual strict pipeline."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    if mode == "prepared":

        inputs.pop("ds2_request")

    snapshot = deepcopy(inputs)

    calls = []

    orchestrator = make_pipeline(
        coverage,
        reviews,
        response,
        decision,
        calls,
    )

    result = execute_e2e_safely(
        orchestrator=orchestrator,
        mode=mode,
        arguments=inputs,
    )

    assert result["execution_status"] == (
        "completed_preparatory"
    )

    assert result["error"] is None

    assert result["result"]["pipeline_status"] == (
        "preparatory"
    )

    assert result["result"]["deliverable_s7"]

    assert result["result"]["report_s8"]

    assert result["lawyer_validated"] is False

    assert result["legal_conclusion"] is None

    assert result["salary_debt"] is None

    assert result["partial_result_returned"] is False

    assert result["automatic_fallback_used"] is False

    assert inputs == snapshot

    expected = ["manifest", "correlation"]

    if mode == "live":

        expected.extend(["authorization", "ds2"])

    assert calls == expected


def test_real_unauthorized_retrieval(linked_e2e_inputs):
    """Block a real pipeline when the authorized query is modified."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    # Keep the independent authorization reference unchanged.
    inputs["ds2_request"]["query"] += SENSITIVE_MARKER

    calls = []

    result = execute_e2e_safely(
        orchestrator=make_pipeline(
            coverage,
            reviews,
            response,
            decision,
            calls,
        ),
        mode="live",
        arguments=inputs,
    )

    assert_safe_failure(
        result,
        "DS2_AUTHORIZATION_FAILED",
    )

    assert calls == [
        "manifest",
        "correlation",
        "authorization",
    ]


def test_real_invalid_ds2_response(linked_e2e_inputs):
    """Normalize a real retrieval contract failure."""

    inputs, coverage, reviews, response, decision = (
        deepcopy(linked_e2e_inputs)
    )

    response["contract_version"] = SENSITIVE_MARKER

    calls = []

    result = execute_e2e_safely(
        orchestrator=make_pipeline(
            coverage,
            reviews,
            response,
            decision,
            calls,
        ),
        mode="live",
        arguments=inputs,
    )

    assert_safe_failure(
        result,
        "DS2_RETRIEVAL_FAILED",
    )

    assert calls == [
        "manifest",
        "correlation",
        "authorization",
        "ds2",
    ]


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_successful_output_isolation(monkeypatch, mode):
    """Prevent mutation of the original successful pipeline result."""

    orchestrator = make_stub()

    original = {
        "pipeline_version": "ds4_strict_e2e.v1",
        "pipeline_status": "preparatory",
        "lawyer_validated": False,
        "legal_conclusion": None,
        "deliverable_s7": {"items": [1]},
    }

    snapshot = deepcopy(original)

    monkeypatch.setattr(
        orchestrator,
        "run" if mode == "prepared" else "run_live",
        lambda **kwargs: original,
    )

    result = execute_e2e_safely(
        orchestrator=orchestrator,
        mode=mode,
        arguments=make_arguments(mode),
    )

    assert result["execution_status"] == (
        "completed_preparatory"
    )

    result["result"]["deliverable_s7"]["items"].clear()

    assert original == snapshot
