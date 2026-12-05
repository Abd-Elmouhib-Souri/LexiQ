"""Permanent qualification of the conditional deliverables gate."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_v1_e2e_conditional_payroll import (
    conditional_inputs,
    e2e_inputs,
    mixed_inputs,
    multi_reviewed_inputs,
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
)

from src.track_a_legal.v1_e2e_conditional_payroll_provider import (
    resolve_conditional_payroll,
)

from src.track_a_legal.v1_conditional_payroll_gate import (
    authorize_conditional_deliverables,
    ConditionalPayrollGateError,
)


@pytest.fixture
def conflicting_resolution(conditional_inputs):
    # Construire une resolution structurellement valide.
    args, decision = conditional_inputs

    resolution = resolve_conditional_payroll(
        **args,
        conditional_provider=lambda **scope: deepcopy(decision),
    )

    assert resolution["backend_trust_checks_passed"] is True

    assert resolution["validation"][
        "no_detected_documentary_conflict"
    ] is False

    return resolution


def authorize(resolution):
    # Executer uniquement la barriere interne.
    return authorize_conditional_deliverables(
        resolution=resolution,
        case_id=resolution["case_id"],
        request_id=resolution["request_id"],
    )


def test_original_business_conflicts_block_generation(
    conflicting_resolution,
):
    # Les empreintes valides ne doivent pas autoriser les livrables.
    resolution = conflicting_resolution
    before = deepcopy(resolution)

    with pytest.raises(
        ConditionalPayrollGateError,
        match="no_detected_documentary_conflict",
    ):
        authorize(resolution)

    assert resolution == before

    print("VALID BACKEND REFERENCES: CONFIRMED")
    print("DOCUMENTARY CONFLICTS: BLOCKED")
    print("PRELIMINARY GENERATION: DENIED")
    print("ORIGINAL RESOLUTION MUTATION: NONE")


def test_modified_conflict_flag_rejected(conflicting_resolution):
    # Modifier le statut global ne doit pas masquer les conflits.
    resolution = conflicting_resolution

    resolution["validation"][
        "no_detected_documentary_conflict"
    ] = True

    with pytest.raises(ConditionalPayrollGateError):
        authorize(resolution)


def test_modified_business_summary_rejected(conflicting_resolution):
    # Les blocages individuels doivent rester determinantes.
    resolution = conflicting_resolution
    validation = resolution["validation"]

    validation["no_detected_documentary_conflict"] = True

    validation["business_assessment"][
        "no_detected_documentary_conflict"
    ] = True

    with pytest.raises(
        ConditionalPayrollGateError,
        match="Conditional documentary conflict detected",
    ):
        authorize(resolution)


@pytest.mark.parametrize("field,value", [
    ("backend_trust_checks_passed", False),
    ("independent_reference_matched", False),
    ("context_origin", "caller_declared"),
    ("resolution_version", "invalid"),
    ("backend_trust_checks_passed", 1),
    ("validation", None),
])
def test_invalid_resolution_rejected(
    conflicting_resolution,
    field,
    value,
):
    # Refuser toute resolution dont les garanties sont invalides.
    resolution = conflicting_resolution
    resolution[field] = value

    with pytest.raises(ConditionalPayrollGateError):
        authorize(resolution)


@pytest.mark.parametrize("scope", ["case_id", "request_id"])
def test_cross_scope_generation_rejected(
    conflicting_resolution,
    scope,
):
    # Interdire la reutilisation entre dossiers ou requetes.
    resolution = conflicting_resolution

    arguments = {
        "resolution": resolution,
        "case_id": resolution["case_id"],
        "request_id": resolution["request_id"],
    }

    arguments[scope] = "foreign-scope"

    with pytest.raises(
        ConditionalPayrollGateError,
        match="Conditional resolution scope mismatch",
    ):
        authorize_conditional_deliverables(**arguments)


@pytest.fixture
def manipulated_summary(conflicting_resolution):
    # Simuler des statuts globaux falsifies.
    resolution = deepcopy(conflicting_resolution)
    validation = resolution["validation"]
    business = validation["business_assessment"]

    validation["no_detected_documentary_conflict"] = True
    business["no_detected_documentary_conflict"] = True

    for item in business["assessments"]:
        item["no_detected_documentary_conflict"] = True
        item["blocking_parameters"] = []

    return resolution


@pytest.mark.parametrize("mutation", [
    "duplicate_scenario",
    "foreign_scenario",
    "missing_scenario",
    "empty_identifier",
    "missing_check",
    "duplicate_check",
    "foreign_check",
    "required_not_supplied",
])
def test_manipulated_business_coverage(
    manipulated_summary,
    mutation,
):
    # Tester les manipulations sans modifier les sources originales.
    resolution = manipulated_summary

    assessments = resolution["validation"][
        "business_assessment"
    ]["assessments"]

    # Neutraliser les anciens conflits pour isoler le controle teste.
    for item in assessments:
        for check in item["checks"]:
            if check["status"] != "not_supplied":
                check["status"] = "matched"

    if mutation == "duplicate_scenario":
        assessments[1] = deepcopy(assessments[0])

    elif mutation == "foreign_scenario":
        assessments[0]["ds5_request_id"] = "foreign-request"

    elif mutation == "missing_scenario":
        assessments.pop()

    elif mutation == "empty_identifier":
        assessments[0]["ds5_request_id"] = ""

    elif mutation == "missing_check":
        assessments[0]["checks"].pop()

    elif mutation == "duplicate_check":
        checks = assessments[0]["checks"]
        checks.append(deepcopy(checks[0]))

    elif mutation == "foreign_check":
        assessments[0]["checks"][0]["parameter"] = (
            "unknown_parameter"
        )

    elif mutation == "required_not_supplied":
        check = next(
            item for item in assessments[0]["checks"]
            if item["parameter"] == "salaire_base_imprime"
        )
        check["status"] = "not_supplied"

    with pytest.raises(ConditionalPayrollGateError):
        authorize(resolution)


def test_hidden_individual_conflict(manipulated_summary):
    # Les conflits individuels doivent bloquer les resumes falsifies.
    with pytest.raises(
        ConditionalPayrollGateError,
        match="Conditional individual business conflict",
    ):
        authorize(manipulated_summary)

    print("HIDDEN INDIVIDUAL CONFLICT: BLOCKED")
    print("MANIPULATED GLOBAL SUMMARY: REJECTED")


def test_coherent_resolution_authorizes_preliminary_generation(
    conditional_inputs,
):
    from src.track_a_legal.v1_ds3_review_integrity import (
        canonical_fingerprint,
    )
    from src.track_a_legal.v1_e2e_salary_correlation import (
        validate_salary_correlation,
    )
    from src.track_a_legal.v1_e2e_salary_correlation_provider import (
        resolve_salary_correlation,
    )

    # Isoler la variante synthetique des fixtures originales.
    args, decision = deepcopy(conditional_inputs)
    context = args["conditional_context"]
    original_exchanges = deepcopy(args["ds5_exchanges"])

    document = next(
        item for item in args["ds3_documents"]
        if item["response"]["document_id"] == context["document_id"]
    )

    response = document["response"]
    fields = response["result"]["fields"]

    # Construire un document synthetique coherent avec DS5.
    fields["base_salary"]["value"] = "500.000"
    fields["work_hours_regime"]["value"] = "48"
    fields["work_hours_regime"]["unreadable_reason"] = None

    # Reconstruire les associations depuis les sources de test.
    manifest = {
        "correlation_version": "ds4_salary_correlation.v1",
        "case_id": args["request"]["case_id"],
        "request_id": args["request"]["request_id"],
        "associations": [
            {
                "ds5_request_id": exchange["request"]["request_id"],
                "association_mode": "document_linked",
                "subject_id": context["subject_id"],
                "document_ids": [context["document_id"]],
            }
            for exchange in args["ds5_exchanges"]
        ],
    }

    correlation_args = {
        "request": args["request"],
        "ds3_documents": args["ds3_documents"],
        "ds5_exchanges": args["ds5_exchanges"],
    }

    correlation = validate_salary_correlation(
        **correlation_args,
        correlation_manifest=manifest,
    )

    # Figer les nouvelles references backend de test.
    salary_decision = {
        "provider_response_version":
            "ds4_salary_correlation_provider.v1",
        "case_id": args["request"]["case_id"],
        "request_id": args["request"]["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "associations_current": True,
        "correlation_manifest": deepcopy(manifest),
        "expected_correlation_sha256":
            canonical_fingerprint(correlation),
    }

    args["salary_resolution"] = resolve_salary_correlation(
        **correlation_args,
        correlation_provider=lambda **scope: deepcopy(salary_decision),
    )

    decision["expected_salary_correlation_sha256"] = (
        args["salary_resolution"]["correlation_sha256"]
    )

    decision["expected_context_sha256"] = (
        canonical_fingerprint(context)
    )

    decision["expected_request_sha256"] = (
        canonical_fingerprint(args["request"])
    )

    before = deepcopy(args)

    # Executer la resolution conditionnelle complete.
    resolution = resolve_conditional_payroll(
        **args,
        conditional_provider=lambda **scope: deepcopy(decision),
    )

    assert resolution["validation"][
        "no_detected_documentary_conflict"
    ] is True

    # Autoriser uniquement la generation preliminaire.
    authorization = authorize(resolution)

    assert authorization["preliminary_generation_allowed"] is True
    assert authorization["conditional_payroll_context"] == context

    assert authorization["human_confirmation_verified"] is False
    assert authorization["official_authenticity_confirmed"] is False
    assert authorization["lawyer_validated"] is False
    assert authorization["salary_debt"] is None
    assert authorization["legal_conclusion"] is None

    assert args["ds5_exchanges"] == original_exchanges
    assert args == before

    print("COHERENT CONDITIONAL SCENARIOS: ACCEPTED")
    print("INDEPENDENT TEST REFERENCES: MATCHED")
    print("PRELIMINARY GENERATION: AUTHORIZED")
    print("ORIGINAL DS5 EXCHANGES: PRESERVED")
    print("AUTOMATIC LEGAL CONCLUSION: NONE")
