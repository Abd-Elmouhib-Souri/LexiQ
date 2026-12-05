import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.track_a_legal.tests.test_v1_conditional_payroll_s7_s8 import (
    inputs,
    build_s7,
    build_s8,
)

from src.track_a_legal.v1_conditional_payroll_context import (
    validate_conditional_payroll_context,
)


@pytest.fixture
def joint_bundle():
    # Charger un support reel produit par DS1 PR89.
    root = Path(__file__).resolve().parents[3]

    path = (
        root / "docs/conditional_case_payroll/"
        "ds4_handoff.example.json"
    )

    return json.loads(path.read_text(encoding="utf-8-sig"))


def validate(bundle):
    return validate_conditional_payroll_context(
        case_id=bundle["conditional_payroll_context"]["case_id"],
        exchanges=bundle["ds5_exchanges"],
        context=bundle["conditional_payroll_context"],
    )


def enrich(context):
    # Construire le nouveau format sur les fixtures historiques.
    context = deepcopy(context)
    context["requires_joint_consumption"] = True

    for scenario in context["scenarios"]:
        scenario["parameter_assessments"] = {
            "groupe_transport": {
                "transmitted_to_ds5": False,
                "verification_status": "not_independently_verified",
                "reason": (
                    "CALLER_DECLARATION_IS_NOT_"
                    "AUTHENTICATED_CONFIRMATION"
                ),
            },
        }

    return context


def test_real_pr89_example(joint_bundle):
    before = deepcopy(joint_bundle)

    result = validate(joint_bundle)

    assert result == before["conditional_payroll_context"]
    assert result["requires_joint_consumption"] is True
    assert result["legal_conclusion"] is None
    assert result["salary_claim"] is None
    assert result["backend_document_association_verified"] is False
    assert joint_bundle == before


@pytest.mark.parametrize("status", ["hypothesis", "confirmed"])
def test_declared_transport_group_remains_context_only(
    joint_bundle, status
):
    context = joint_bundle["conditional_payroll_context"]

    for scenario in context["scenarios"]:
        scenario["parameter_states"]["groupe_transport"].update(
            value="cadres",
            status=status,
        )

    before = deepcopy(joint_bundle)

    result = validate(joint_bundle)

    assert result == context

    for scenario in result["scenarios"]:
        assert scenario["parameter_states"]["groupe_transport"]["value"] == "cadres"
        assert scenario["parameter_assessments"]["groupe_transport"][
            "transmitted_to_ds5"
        ] is False

    assert result["association_status"] == "caller_declared"
    assert result["backend_document_association_verified"] is False
    assert joint_bundle == before


@pytest.mark.parametrize("mutation", [
    "joint_false",
    "joint_integer",
    "joint_missing",
    "assessment_missing",
    "assessment_empty",
    "transmitted_true",
    "transmitted_integer",
    "verified_status",
    "modified_reason",
    "extra_assessment",
    "group_injection",
    "group_null",
    "promoted_association",
    "legal_conclusion",
    "salary_claim",
    "missing_exchange",
])
def test_unsafe_joint_handoff_rejected(joint_bundle, mutation):
    context = joint_bundle["conditional_payroll_context"]
    scenario = context["scenarios"][0]
    assessments = scenario["parameter_assessments"]
    assessment = assessments["groupe_transport"]

    if mutation == "joint_false":
        context["requires_joint_consumption"] = False

    elif mutation == "joint_integer":
        context["requires_joint_consumption"] = 1

    elif mutation == "joint_missing":
        context.pop("requires_joint_consumption")

    elif mutation == "assessment_missing":
        scenario.pop("parameter_assessments")

    elif mutation == "assessment_empty":
        scenario["parameter_assessments"] = {}

    elif mutation == "transmitted_true":
        assessment["transmitted_to_ds5"] = True

    elif mutation == "transmitted_integer":
        assessment["transmitted_to_ds5"] = 0

    elif mutation == "verified_status":
        assessment["verification_status"] = "verified"

    elif mutation == "modified_reason":
        assessment["reason"] = "Authenticated"

    elif mutation == "extra_assessment":
        assessments["foreign"] = {}

    elif mutation in ("group_injection", "group_null"):
        primes = joint_bundle["ds5_exchanges"][0][
            "request"
        ]["params"]["primes_imprimees"]

        prime = next(
            p for p in primes
            if p["code"] == "prime_transport"
        )

        prime["groupe"] = (
            "cadres" if mutation == "group_injection" else None
        )

    elif mutation == "promoted_association":
        context["backend_document_association_verified"] = True

    elif mutation == "legal_conclusion":
        context["legal_conclusion"] = "approved"

    elif mutation == "salary_claim":
        context["salary_claim"] = "44.533"

    elif mutation == "missing_exchange":
        joint_bundle["ds5_exchanges"].pop()

    before = deepcopy(joint_bundle)

    with pytest.raises(ValueError):
        validate(joint_bundle)

    assert joint_bundle == before


def test_joint_metadata_preserved_in_s7_s8(inputs):
    request, analysis, exchanges, context = inputs

    updated = (
        request, analysis, exchanges, enrich(context)
    )

    before = deepcopy(updated)

    s7 = build_s7(updated)
    s8 = build_s8(updated, s7)

    assert s7["conditional_payroll_context"] == updated[3]
    assert s8["conditional_payroll_context"] == updated[3]

    assessments = s8["ds5_salary_context"]["salary_assessments"]

    for exchange, assessment in zip(exchanges, assessments):
        assert assessment["original_request"] == exchange["request"]
        assert assessment["original_response"] == exchange["response"]

    assert updated == before


@pytest.mark.parametrize("field", [
    "requires_joint_consumption",
    "parameter_assessments",
])
def test_joint_metadata_removed_from_s7_rejected(inputs, field):
    request, analysis, exchanges, context = inputs

    updated = (
        request, analysis, exchanges, enrich(context)
    )

    s7 = build_s7(updated)

    if field == "requires_joint_consumption":
        s7["conditional_payroll_context"].pop(field)
    else:
        s7["conditional_payroll_context"]["scenarios"][0].pop(field)

    with pytest.raises(ValueError):
        build_s8(updated, s7)
