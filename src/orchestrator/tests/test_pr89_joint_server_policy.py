import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.orchestrator.strict_ds4_backend import BackendTrustError

from src.orchestrator.strict_ds4_conditional_plan import (
    validate_server_conditional_plan,
)


@pytest.fixture
def joint_plan():
    # Charger le nouveau handoff officiel DS1.
    root = Path(__file__).resolve().parents[3]

    bundle = json.loads(
        (root / "docs/conditional_case_payroll/"
         "ds4_handoff.example.json").read_text(
            encoding="utf-8-sig"
        )
    )

    context = bundle["conditional_payroll_context"]

    return {
        "expected_ds3_document_ids": [context["document_id"]],
        "expected_ds5_request_ids": [
            e["request"]["request_id"]
            for e in bundle["ds5_exchanges"]
        ],
        "correlation_manifest": {},
        "conditional_context_required": True,
        "conditional_payroll_context": context,
        "joint_handoff_required": True,
    }


def strip_joint_metadata(context):
    # Simuler une tentative de retour au contrat historique.
    context.pop("requires_joint_consumption", None)

    for scenario in context["scenarios"]:
        scenario.pop("parameter_assessments", None)


def test_authorized_joint_plan(joint_plan):
    original = deepcopy(joint_plan)

    result = validate_server_conditional_plan(joint_plan)

    assert result == original
    assert result["joint_handoff_required"] is True
    assert joint_plan == original


def test_joint_plan_copy_isolation(joint_plan):
    original = deepcopy(joint_plan)

    result = validate_server_conditional_plan(joint_plan)

    result["conditional_payroll_context"].clear()

    assert joint_plan == original


@pytest.mark.parametrize("mutation", [
    "all_metadata_removed",
    "root_metadata_removed",
    "scenario_metadata_removed",
    "joint_flag_false",
    "joint_flag_integer",
    "policy_missing",
    "policy_false",
    "policy_integer",
    "policy_null",
    "context_missing",
    "conditional_disabled",
    "empty_assessments",
    "empty_scenarios",
])
def test_joint_policy_bypass_rejected(joint_plan, mutation):
    context = joint_plan["conditional_payroll_context"]

    if mutation == "all_metadata_removed":
        strip_joint_metadata(context)

    elif mutation == "root_metadata_removed":
        context.pop("requires_joint_consumption")

    elif mutation == "scenario_metadata_removed":
        context["scenarios"][0].pop("parameter_assessments")

    elif mutation == "joint_flag_false":
        context["requires_joint_consumption"] = False

    elif mutation == "joint_flag_integer":
        context["requires_joint_consumption"] = 1

    elif mutation == "policy_missing":
        joint_plan.pop("joint_handoff_required")

    elif mutation == "policy_false":
        joint_plan["joint_handoff_required"] = False

    elif mutation == "policy_integer":
        joint_plan["joint_handoff_required"] = 1

    elif mutation == "policy_null":
        joint_plan["joint_handoff_required"] = None

    elif mutation == "context_missing":
        joint_plan["conditional_payroll_context"] = None

    elif mutation == "conditional_disabled":
        joint_plan["conditional_context_required"] = False

    elif mutation == "empty_assessments":
        context["scenarios"][0]["parameter_assessments"] = {}

    elif mutation == "empty_scenarios":
        context["scenarios"] = []

    before = deepcopy(joint_plan)

    with pytest.raises(BackendTrustError):
        validate_server_conditional_plan(joint_plan)

    assert joint_plan == before


@pytest.mark.parametrize("explicit_policy", [True, False])
def test_legacy_plan_preserved(joint_plan, explicit_policy):
    strip_joint_metadata(
        joint_plan["conditional_payroll_context"]
    )

    if explicit_policy:
        joint_plan["joint_handoff_required"] = False
    else:
        joint_plan.pop("joint_handoff_required")

    assert validate_server_conditional_plan(joint_plan) == joint_plan
