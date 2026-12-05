"""Safe execution boundary for future DS1 integration."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_e2e_orchestrator import (
    StrictDS4E2EOrchestrator,
)

from src.track_a_legal.v1_e2e_manifest_provider import (
    ManifestTrustError,
)

from src.track_a_legal.v1_e2e_preflight import (
    E2EPreflightError,
)

from src.track_a_legal.v1_ds3_review_trust import (
    ReviewTrustError,
)

from src.track_a_legal.v1_e2e_salary_correlation_provider import (
    SalaryCorrelationTrustError,
)

from src.track_a_legal.v1_e2e_ds2_authorization import (
    DS2AuthorizationError,
)

from src.track_a_legal.v1_e2e_ds2_retrieval import (
    DS2RetrievalError,
)

from src.track_a_legal.v1_conditional_payroll_policy import (
    ConditionalPayrollPolicyError,
)
from src.track_a_legal.v1_e2e_conditional_payroll_provider import (
    ConditionalPayrollTrustError,
)
from src.track_a_legal.v1_conditional_payroll_gate import (
    ConditionalPayrollGateError,
)


# Explicit allowlist of public failure descriptions.
# Never expose original exception messages or traceback data.
ERROR_POLICIES = (
    (
        ManifestTrustError,
        "COVERAGE_TRUST_FAILED",
        "Coverage trust validation failed.",
    ),
    (
        ReviewTrustError,
        "DOCUMENT_REVIEW_FAILED",
        "Documentary review validation failed.",
    ),
    (
        E2EPreflightError,
        "BUSINESS_PREFLIGHT_FAILED",
        "Business preflight validation failed.",
    ),
    (
        SalaryCorrelationTrustError,
        "SALARY_CORRELATION_FAILED",
        "Salary correlation validation failed.",
    ),
    (
        DS2AuthorizationError,
        "DS2_AUTHORIZATION_FAILED",
        "Legal retrieval authorization failed.",
    ),
    (
        DS2RetrievalError,
        "DS2_RETRIEVAL_FAILED",
        "Legal retrieval failed.",
    ),
    (
        ValueError,
        "VALIDATION_FAILED",
        "Execution validation failed.",
    ),
)


def _build_failure(
    *,
    mode,
    code,
    message,
):
    """Return a minimized failure without partial results."""

    return {
        "execution_version": "ds4_safe_e2e_execution.v1",
        "execution_mode": mode,
        "execution_status": "blocked",
        "result": None,
        "error": {
            "code": code,
            "message": message,
            "automatic_retry_allowed": False,
            "manual_resolution_required": True,
        },
        "partial_result_returned": False,
        "automatic_fallback_used": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
        "salary_debt": None,
    }


def _normalize_failure(error, mode):
    """Classify failures by type, never by sensitive messages."""

    # Sanitize conditional execution failures without exposing internals.
    if isinstance(error, (
        ConditionalPayrollPolicyError,
        ConditionalPayrollTrustError,
        ConditionalPayrollGateError,
    )):
        return _build_failure(
            mode=mode,
            code="VALIDATION_FAILED",
            message="Conditional payroll execution rejected.",
        )

    for exception_type, code, message in ERROR_POLICIES:

        if isinstance(error, exception_type):

            return _build_failure(
                mode=mode,
                code=code,
                message=message,
            )

    # Unexpected technical exceptions receive a generic message.
    return _build_failure(
        mode=mode,
        code="INTERNAL_EXECUTION_FAILED",
        message="Internal execution failed.",
    )


def execute_e2e_safely(
    *,
    orchestrator: StrictDS4E2EOrchestrator,
    mode: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Execute a strict pipeline without exposing internal errors."""

    # Do not reflect unvalidated caller-controlled mode values.
    if not isinstance(mode, str) or mode not in (
        "prepared",
        "live",
    ):

        return _build_failure(
            mode="unknown",
            code="VALIDATION_FAILED",
            message="Invalid execution mode.",
        )

    if not isinstance(
        orchestrator,
        StrictDS4E2EOrchestrator,
    ):

        return _build_failure(
            mode=mode,
            code="VALIDATION_FAILED",
            message="Invalid orchestrator configuration.",
        )

    if not isinstance(arguments, dict):

        return _build_failure(
            mode=mode,
            code="VALIDATION_FAILED",
            message="Invalid execution arguments.",
        )

    # Require an exact argument structure for the selected mode.
    required_fields = {
        "request",
        "ds3_documents",
        "ds5_exchanges",
    }

    if mode == "live":

        required_fields.add("ds2_request")

    optional_fields = {
        "conditional_payroll_context",
    }

    supplied_fields = set(arguments)

    if (
        not required_fields.issubset(supplied_fields)
        or not supplied_fields.issubset(
            required_fields | optional_fields
        )
    ):

        return _build_failure(
            mode=mode,
            code="VALIDATION_FAILED",
            message="Invalid execution argument structure.",
        )

    try:

        # Isolate original caller data.
        prepared_arguments = deepcopy(arguments)

        if mode == "prepared":

            result = orchestrator.run(
                **prepared_arguments
            )

        else:

            result = orchestrator.run_live(
                **prepared_arguments
            )

        # Never return malformed or legally conclusive results.
        if not isinstance(result, dict):

            raise ValueError(
                "Invalid strict execution result."
            )

        if result.get("pipeline_version") != (
            "ds4_strict_e2e.v1"
        ):

            raise ValueError(
                "Invalid strict execution version."
            )

        if result.get("pipeline_status") != "preparatory":

            raise ValueError(
                "Invalid strict execution status."
            )

        if result.get("lawyer_validated") is not False:

            raise ValueError(
                "Unexpected legal validation."
            )

        if (
            "legal_conclusion" not in result
            or result["legal_conclusion"] is not None
        ):

            raise ValueError(
                "Unexpected legal conclusion."
            )

        safe_result = deepcopy(result)

    except Exception as error:

        # Fail closed without retrying, falling back or exporting
        # incomplete reports, request contents or exception messages.
        return _normalize_failure(
            error,
            mode,
        )

    # A completed execution is still only preparatory.
    return {
        "execution_version": "ds4_safe_e2e_execution.v1",
        "execution_mode": mode,
        "execution_status": "completed_preparatory",
        "result": safe_result,
        "error": None,
        "partial_result_returned": False,
        "automatic_fallback_used": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
        "salary_debt": None,
    }
