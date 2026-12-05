"""Conditional routing security integration tests."""

from copy import deepcopy
from unittest.mock import Mock

import pytest

import src.track_a_legal.v1_e2e_orchestrator as engine

from src.track_a_legal.v1_e2e_safe_execution import (
    execute_e2e_safely,
)
from src.track_a_legal.v1_conditional_payroll_policy import (
    ConditionalPayrollPolicyError,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


@pytest.fixture
def routing_inputs(monkeypatch):
    # Isoler la frontiere de routage des autres controles E2E.
    request = {
        "case_id": "CASE-ROUTING-001",
        "request_id": "REQ-ROUTING-001",
    }

    arguments = {
        "request": request,
        "ds3_documents": [],
        "ds5_exchanges": [],
    }

    policy = {
        "policy_version":
            "ds4_conditional_execution_policy.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "policy_current": True,
        "conditional_context_required": True,
        "expected_request_sha256":
            canonical_fingerprint(request),
    }

    coverage = {
        "case_id": request["case_id"],
        "request_id": request["request_id"],
    }

    monkeypatch.setattr(
        engine,
        "resolve_e2e_coverage",
        Mock(return_value={"coverage": coverage}),
    )

    monkeypatch.setattr(
        engine,
        "validate_e2e_preflight",
        Mock(return_value={"preflight_validated": True}),
    )

    monkeypatch.setattr(
        engine.StrictDS4E2EOrchestrator,
        "_resolve_salary_correlation",
        Mock(return_value={}),
    )

    monkeypatch.setattr(
        engine.StrictDS4E2EOrchestrator,
        "_assess_salary_business",
        Mock(return_value={}),
    )

    # Detecter tout appel interdit apres le rejet.
    forbidden = {}

    for name in (
        "analyze_case_v1",
        "generate_legal_deliverables_s7",
        "generate_legal_report_s8",
        "prepare_e2e_ds2_sources",
        "authorize_ds2_retrieval",
        "resolve_conditional_payroll",
    ):
        forbidden[name] = Mock(
            side_effect=AssertionError(
                f"Forbidden execution: {name}"
            )
        )

        monkeypatch.setattr(
            engine, name, forbidden[name]
        )

    provider = Mock(return_value=deepcopy(policy))

    orchestrator = engine.StrictDS4E2EOrchestrator(
        manifest_provider=lambda **scope: {},
        conditional_policy_provider=provider,
        conditional_provider=Mock(),
        retrieval_provider=Mock(),
        ds2_authorization_provider=Mock(),
    )

    return orchestrator, arguments, provider, forbidden


@pytest.mark.parametrize("mode", ["prepared", "live"])
@pytest.mark.parametrize("context_mode", [
    "omitted",
    "null",
    "empty",
])
def test_mandatory_context_cannot_be_bypassed(
    routing_inputs,
    mode,
    context_mode,
):
    orchestrator, arguments, provider, forbidden = routing_inputs

    if mode == "live":
        arguments["ds2_request"] = {}

    if context_mode == "null":
        arguments["conditional_payroll_context"] = None

    elif context_mode == "empty":
        arguments["conditional_payroll_context"] = {}

    before = deepcopy(arguments)

    # Verifier directement le rejet par l'orchestrateur.
    method = (
        orchestrator.run
        if mode == "prepared"
        else orchestrator.run_live
    )

    with pytest.raises(
        ConditionalPayrollPolicyError,
        match="Mandatory conditional payroll context missing",
    ):
        method(**arguments)

    # Verifier le meme rejet via le point d'entree securise.
    result = execute_e2e_safely(
        orchestrator=orchestrator,
        mode=mode,
        arguments=arguments,
    )

    assert "Conditional payroll execution rejected." in str(result)
    assert "VALIDATION_FAILED" in str(result)

    assert provider.call_count == 2

    for call in provider.call_args_list:
        assert call.kwargs == {
            "case_id": arguments["request"]["case_id"],
            "request_id": arguments["request"]["request_id"],
        }

    for dependency in forbidden.values():
        dependency.assert_not_called()

    assert arguments == before

    print(f"{mode.upper()} / {context_mode}: BLOCKED")


@pytest.mark.parametrize("field", [
    "conditional_authorization",
    "conditional_policy_provider",
    "conditional_provider",
    "salary_resolution",
])
def test_client_cannot_inject_internal_authorization(
    routing_inputs,
    field,
):
    orchestrator, arguments, provider, forbidden = routing_inputs

    arguments[field] = {"authorized": True}

    result = execute_e2e_safely(
        orchestrator=orchestrator,
        mode="prepared",
        arguments=arguments,
    )

    assert "VALIDATION_FAILED" in str(result)
    assert "Invalid execution argument structure." in str(result)

    provider.assert_not_called()

    for dependency in forbidden.values():
        dependency.assert_not_called()


from src.track_a_legal.tests.test_v1_e2e_conditional_payroll import (
    conditional_inputs,
    e2e_inputs,
    mixed_inputs,
    multi_reviewed_inputs,
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
)

from src.track_a_legal.v1_conditional_payroll_gate import (
    ConditionalPayrollGateError,
)


@pytest.mark.parametrize("mode", ["prepared", "live"])
def test_documentary_conflicts_block_pipeline(
    conditional_inputs,
    monkeypatch,
    mode,
):
    # Reutiliser les veritables sources conditionnelles de test.
    args, decision = deepcopy(conditional_inputs)

    request = args["request"]

    arguments = {
        "request": request,
        "ds3_documents": args["ds3_documents"],
        "ds5_exchanges": args["ds5_exchanges"],
        "conditional_payroll_context": args["conditional_context"],
    }

    if mode == "live":
        arguments["ds2_request"] = {}

    before = deepcopy(arguments)

    policy = {
        "policy_version":
            "ds4_conditional_execution_policy.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "policy_current": True,
        "conditional_context_required": True,
        "expected_request_sha256":
            canonical_fingerprint(request),
    }

    # Isoler les controles amont deja qualifies.
    coverage = {
        "case_id": request["case_id"],
        "request_id": request["request_id"],
    }

    monkeypatch.setattr(
        engine,
        "resolve_e2e_coverage",
        Mock(return_value={"coverage": coverage}),
    )

    monkeypatch.setattr(
        engine,
        "validate_e2e_preflight",
        Mock(return_value={"preflight_validated": True}),
    )

    monkeypatch.setattr(
        engine.StrictDS4E2EOrchestrator,
        "_resolve_salary_correlation",
        Mock(return_value=deepcopy(args["salary_resolution"])),
    )

    monkeypatch.setattr(
        engine.StrictDS4E2EOrchestrator,
        "_assess_salary_business",
        Mock(return_value={}),
    )

    # Conserver le veritable validateur et la veritable barriere.
    resolver = Mock(wraps=engine.resolve_conditional_payroll)
    gate = Mock(wraps=engine.authorize_conditional_deliverables)

    monkeypatch.setattr(
        engine, "resolve_conditional_payroll", resolver
    )

    monkeypatch.setattr(
        engine, "authorize_conditional_deliverables", gate
    )

    # Interdire toute execution en aval du blocage.
    forbidden = {}

    for name in (
        "analyze_case_v1",
        "generate_legal_deliverables_s7",
        "generate_legal_report_s8",
        "authorize_ds2_retrieval",
        "prepare_e2e_ds2_sources",
    ):
        forbidden[name] = Mock(
            side_effect=AssertionError(
                f"Forbidden execution: {name}"
            )
        )

        monkeypatch.setattr(engine, name, forbidden[name])

    policy_provider = Mock(return_value=deepcopy(policy))
    conditional_provider = Mock(return_value=deepcopy(decision))

    orchestrator = engine.StrictDS4E2EOrchestrator(
        manifest_provider=lambda **scope: {},
        conditional_policy_provider=policy_provider,
        conditional_provider=conditional_provider,
        retrieval_provider=Mock(),
        ds2_authorization_provider=Mock(),
    )

    method = (
        orchestrator.run
        if mode == "prepared"
        else orchestrator.run_live
    )

    # Verifier le rejet effectif pour conflit documentaire.
    with pytest.raises(
        ConditionalPayrollGateError,
        match="no_detected_documentary_conflict",
    ):
        method(**arguments)

    # Verifier la normalisation securisee de la meme erreur.
    result = execute_e2e_safely(
        orchestrator=orchestrator,
        mode=mode,
        arguments=arguments,
    )

    assert "VALIDATION_FAILED" in str(result)
    assert "Conditional payroll execution rejected." in str(result)
    assert "no_detected_documentary_conflict" not in str(result)

    assert resolver.call_count == 2
    assert gate.call_count == 2
    assert conditional_provider.call_count == 2

    for call in gate.call_args_list:
        resolution = call.kwargs["resolution"]

        assert resolution["backend_trust_checks_passed"] is True
        assert resolution["independent_reference_matched"] is True

        validation = resolution["validation"]

        assert validation["no_detected_documentary_conflict"] is False

        for item in validation["business_assessment"]["assessments"]:
            assert set(item["blocking_parameters"]) == {
                "salaire_base_imprime",
                "regime_heures",
            }

    for dependency in forbidden.values():
        dependency.assert_not_called()

    assert arguments == before

    print(f"{mode.upper()} DOCUMENTARY CONFLICTS: BLOCKED")
    print("VALID BACKEND REFERENCES: CONFIRMED")
    print("REAL CONDITIONAL GATE: EXECUTED")
    print("UNAUTHORIZED GENERATION: NONE")
    print("INTERNAL ERROR EXPOSURE: NONE")
    print("ORIGINAL INPUT MUTATION: NONE")
