"""Server-side conditional execution plan validation."""

from copy import deepcopy

from .strict_ds4_backend import BackendTrustError


def validate_server_conditional_plan(plan):
    """Require an explicit server-side routing decision."""

    if not isinstance(plan, dict):
        raise BackendTrustError(
            "Independent server plan required"
        )

    plan = deepcopy(plan)

    expected_keys = {
        "expected_ds3_document_ids",
        "expected_ds5_request_ids",
        "correlation_manifest",
        "conditional_context_required",
        "conditional_payroll_context",
    }

    # Reject missing or unexpected plan fields.
    if set(plan) not in (
        expected_keys,
        expected_keys | {"joint_handoff_required"},
    ):
        raise BackendTrustError(
            "Invalid conditional execution plan"
        )

    required = plan["conditional_context_required"]
    context = plan["conditional_payroll_context"]

    # Reject implicit or non-boolean routing decisions.
    if type(required) is not bool:
        raise BackendTrustError(
            "Explicit conditional execution policy required"
        )

    # Reject omission when conditional execution is mandatory.
    if required:
        if not isinstance(context, dict) or not context:
            raise BackendTrustError(
                "Mandatory server conditional context missing"
            )

    # Reject unauthorized context in non-conditional execution.
    elif context is not None:
        raise BackendTrustError(
            "Unexpected server conditional context"
        )

    joint_required = plan.get("joint_handoff_required", False)

    if type(joint_required) is not bool:
        raise BackendTrustError(
            "Invalid joint handoff server policy"
        )

    if joint_required and not required:
        raise BackendTrustError(
            "Joint handoff requires conditional execution"
        )

    if joint_required:
        if context.get("requires_joint_consumption") is not True:
            raise BackendTrustError(
                "Mandatory joint handoff metadata missing"
            )

        scenarios = context.get("scenarios")

        if (
            not isinstance(scenarios, list)
            or not scenarios
            or any(
                not isinstance(scenario, dict)
                or not isinstance(
                    scenario.get("parameter_assessments"), dict
                )
                or not scenario["parameter_assessments"]
                for scenario in scenarios
            )
        ):
            raise BackendTrustError(
                "Mandatory joint parameter assessments missing"
            )

    # Un contexte PR89 ne peut pas definir lui-meme sa politique.
    elif isinstance(context, dict) and (
        "requires_joint_consumption" in context
        or any(
            isinstance(scenario, dict)
            and "parameter_assessments" in scenario
            for scenario in (context.get("scenarios") or [])
        )
    ):
        raise BackendTrustError(
            "Joint handoff requires explicit server authorization"
        )

    return plan
