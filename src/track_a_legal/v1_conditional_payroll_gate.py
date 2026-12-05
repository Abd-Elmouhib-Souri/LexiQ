"""Fail-closed gate for preliminary conditional payroll deliverables."""

from copy import deepcopy

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


from src.track_a_legal.v1_conditional_payroll_business import (
    FIELD_MAPPING,
    REQUIRED_DOCUMENTARY_PARAMETERS,
)


class ConditionalPayrollGateError(ValueError):
    """Block unsafe conditional payroll deliverable generation."""


def _require(condition, message):
    """Reject missing or inconsistent authorization requirements."""

    if not condition:
        raise ConditionalPayrollGateError(message)


def authorize_conditional_deliverables(
    *,
    resolution,
    case_id,
    request_id,
):
    """Allow preliminary generation only after consistent resolution.

    This internal gate must receive the result of the configured
    backend resolution, never a client-supplied authorization.
    """

    resolution = deepcopy(resolution)

    _require(
        isinstance(resolution, dict),
        "Invalid conditional payroll resolution.",
    )

    _require(
        resolution.get("resolution_version")
        == "ds4_conditional_payroll_resolution.v1",
        "Unsupported conditional resolution version.",
    )

    _require(
        resolution.get("case_id") == case_id
        and resolution.get("request_id") == request_id,
        "Conditional resolution scope mismatch.",
    )

    _require(
        resolution.get("context_origin")
        == "configured_backend_provider",
        "Conditional backend origin required.",
    )

    for field in (
        "backend_trust_checks_passed",
        "independent_reference_matched",
    ):
        _require(
            resolution.get(field) is True,
            f"Conditional trust requirement failed: {field}.",
        )

    validation = resolution.get("validation")

    _require(
        isinstance(validation, dict),
        "Missing conditional validation.",
    )

    _require(
        validation.get("validation_version")
        == "ds4_e2e_conditional_payroll_validation.v1",
        "Invalid conditional validation version.",
    )

    _require(
        validation.get("case_id") == case_id
        and validation.get("request_id") == request_id,
        "Conditional validation scope mismatch.",
    )

    # Require all structural and documentary checks.
    for field in (
        "correlation_consistency_validated",
        "document_evidence_consistency_validated",
        "documentary_citation_consistency_validated",
        "documentary_identity_consistency_validated",
        "business_assessment_performed",
        "no_detected_documentary_conflict",
    ):
        _require(
            validation.get(field) is True,
            f"Conditional generation blocked: {field}.",
        )

    context = validation.get("conditional_payroll_context")

    _require(
        isinstance(context, dict),
        "Missing validated conditional context.",
    )

    # Verify the preserved context against the resolved digest.
    context_digest = canonical_fingerprint(context)

    _require(
        context_digest
        == validation.get("conditional_context_sha256")
        == resolution.get("conditional_context_sha256"),
        "Conditional context integrity mismatch.",
    )

    _require(
        validation.get("salary_correlation_sha256")
        == resolution.get("salary_correlation_sha256")
        and bool(resolution.get("salary_correlation_sha256")),
        "Conditional salary correlation integrity mismatch.",
    )

    business = validation.get("business_assessment")

    _require(
        isinstance(business, dict)
        and business.get("assessment_version")
        == "ds4_conditional_payroll_business.v1"
        and business.get("case_id") == case_id
        and business.get("document_id") == context.get("document_id")
        and business.get("no_detected_documentary_conflict") is True,
        "Conditional business assessment rejected.",
    )

    assessments = business.get("assessments")
    scenarios = context.get("scenarios")

    _require(
        isinstance(assessments, list)
        and isinstance(scenarios, list)
        and len(scenarios) > 0
        and len(assessments) == len(scenarios)
        == validation.get("scenario_count"),
        "Conditional business scenario coverage mismatch.",
    )

    # Require exact scenario coverage without duplicates.
    _require(
        all(isinstance(item, dict) for item in scenarios)
        and all(isinstance(item, dict) for item in assessments),
        "Invalid conditional scenario records.",
    )

    expected_ids = [
        item.get("request_id")
        for item in scenarios
    ]

    assessed_ids = [
        item.get("ds5_request_id")
        for item in assessments
    ]

    for identifiers in (expected_ids, assessed_ids):
        _require(
            all(
                isinstance(value, str) and value.strip()
                for value in identifiers
            ),
            "Invalid conditional scenario identifier.",
        )

        _require(
            len(set(identifiers)) == len(identifiers),
            "Duplicate conditional scenario identifier.",
        )

    _require(
        set(expected_ids) == set(assessed_ids),
        "Conditional scenario identifiers mismatch.",
    )

    expected_checks = set(FIELD_MAPPING.values()) | {
        "anciennete_annees",
        "documentary_period",
        "primes_imprimees",
    }

    required_checks = REQUIRED_DOCUMENTARY_PARAMETERS | {
        "documentary_period",
        "primes_imprimees",
    }

    # Reject every remaining documentary blocker.
    for item in assessments:
        _require(
            isinstance(item, dict)
            and item.get("no_detected_documentary_conflict") is True
            and item.get("blocking_parameters") == [],
            "Conditional documentary conflict detected.",
        )

    # Recheck individual business results, not only summaries.
    for item in assessments:
        checks = item.get("checks")

        _require(
            isinstance(checks, list)
            and all(isinstance(check, dict) for check in checks),
            "Invalid conditional business checks.",
        )

        parameters = [
            check.get("parameter") for check in checks
        ]

        _require(
            all(isinstance(name, str) for name in parameters),
            "Invalid conditional parameter identifier.",
        )

        _require(
            len(parameters) == len(set(parameters))
            and set(parameters) == expected_checks,
            "Conditional business check coverage mismatch.",
        )

        for check in checks:
            allowed = (
                {"matched"}
                if check["parameter"] in required_checks
                else {"matched", "not_supplied"}
            )

            _require(
                check.get("status") in allowed,
                "Conditional individual business conflict.",
            )

    # Prevent automatic legal conclusions.
    for source in (resolution, validation, business):
        _require(
            source.get("salary_debt") is None
            and source.get("legal_conclusion") is None,
            "Unauthorized conditional legal conclusion.",
        )

    return {
        "authorization_version":
            "ds4_conditional_deliverables_gate.v1",
        "case_id": case_id,
        "request_id": request_id,
        "preliminary_generation_allowed": True,
        "conditional_context_sha256": context_digest,
        "conditional_payroll_context": deepcopy(context),
        "human_confirmation_verified": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "salary_debt": None,
        "legal_conclusion": None,
    }
