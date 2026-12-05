from copy import deepcopy
from dataclasses import replace

import pytest

from src.orchestrator.strict_ds4_backend import BackendTrustError

from src.orchestrator.tests.test_strict_ds4_conditional_backend import (
    conditional_server_case,
    coherent_e2e_inputs,
    positive_backend,
    retrieval_inputs,
    pipeline_inputs,
    context_inputs,
    multi_context_inputs,
    multi_reviewed_inputs,
    mixed_inputs,
    e2e_inputs,
    live_inputs,
    valid_ds2_response,
    scope,
)

from src.track_a_legal.tests.test_v1_pr89_joint_handoff import enrich

from src.orchestrator.tests.test_pr89_joint_server_policy import (
    strip_joint_metadata,
)


@pytest.fixture
def joint_server_case(conditional_server_case):
    # Reutiliser le backend et les references V9 coherentes.
    backend, store, record, calls, response = conditional_server_case

    joint = replace(
        deepcopy(record),
        joint_handoff_required=True,
    )

    joint.inputs["conditional_payroll_context"] = enrich(
        joint.inputs["conditional_payroll_context"]
    )

    backend.load_record = lambda **_: deepcopy(joint)

    return backend, joint, calls


@pytest.mark.parametrize("live", [False, True])
def test_valid_joint_execution(joint_server_case, live):
    backend, record, calls = joint_server_case

    original = deepcopy(record)

    result = backend.run(live=live)

    assert result["pipeline_status"] == "preparatory"
    assert record == original

    before_calls = deepcopy(calls)

    # Verifier la restitution idempotente.
    assert backend.run(live=live) == result
    assert calls == before_calls


@pytest.mark.parametrize("mutation", [
    "all_metadata_removed",
    "root_flag_removed",
    "scenario_assessment_removed",
])
def test_missing_joint_metadata_before_first_access(
    joint_server_case, mutation
):
    backend, record, calls = joint_server_case

    changed = deepcopy(record)
    context = changed.inputs["conditional_payroll_context"]

    if mutation == "all_metadata_removed":
        strip_joint_metadata(context)

    elif mutation == "root_flag_removed":
        context.pop("requires_joint_consumption")

    else:
        context["scenarios"][0].pop("parameter_assessments")

    backend.load_record = lambda **_: deepcopy(changed)

    before_calls = deepcopy(calls)

    with pytest.raises(BackendTrustError):
        backend.run(live=True)

    assert calls == before_calls


@pytest.mark.parametrize("mutation", [
    "all_metadata_removed",
    "policy_disabled",
    "policy_and_metadata_removed",
    "assessment_reason_modified",
])
def test_joint_snapshot_mutation_rejected(
    joint_server_case, mutation
):
    backend, record, calls = joint_server_case

    # Fixer l empreinte du snapshot autorise.
    backend.conditional_policy(**scope(backend))

    changed = deepcopy(record)
    context = changed.inputs["conditional_payroll_context"]

    if mutation == "all_metadata_removed":
        strip_joint_metadata(context)

    elif mutation == "policy_disabled":
        changed = replace(
            changed,
            joint_handoff_required=False,
        )

    elif mutation == "policy_and_metadata_removed":
        changed = replace(
            changed,
            joint_handoff_required=False,
        )
        strip_joint_metadata(context)

    else:
        context["scenarios"][0]["parameter_assessments"][
            "groupe_transport"
        ]["reason"] = "FORGED_CONFIRMATION"

    backend.load_record = lambda **_: deepcopy(changed)

    before_calls = deepcopy(calls)

    with pytest.raises(BackendTrustError):
        backend.run(live=True)

    assert calls == before_calls


@pytest.mark.parametrize("live", [False, True])
def test_joint_cached_result_cannot_bypass_policy(
    joint_server_case, live
):
    backend, record, calls = joint_server_case

    result = backend.run(live=live)
    assert result["pipeline_status"] == "preparatory"

    before_calls = deepcopy(calls)

    # Retirer simultanement politique et metadonnees.
    changed = replace(
        deepcopy(record),
        joint_handoff_required=False,
    )

    strip_joint_metadata(
        changed.inputs["conditional_payroll_context"]
    )

    backend.load_record = lambda **_: deepcopy(changed)

    with pytest.raises(
        BackendTrustError,
        match="Server execution changed during use",
    ):
        backend.run(live=live)

    assert calls == before_calls
