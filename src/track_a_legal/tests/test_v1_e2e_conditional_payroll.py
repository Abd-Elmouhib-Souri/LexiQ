"""Qualification of conditional payroll correlation and backend integrity."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.track_a_legal.tests.test_v1_e2e_orchestrator import (
    e2e_inputs,
    mixed_inputs,
    multi_reviewed_inputs,
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)
from src.track_a_legal.v1_e2e_salary_correlation import (
    validate_salary_correlation,
)
from src.track_a_legal.v1_e2e_salary_correlation_provider import (
    resolve_salary_correlation,
)
from src.track_a_legal.v1_e2e_conditional_payroll_provider import (
    resolve_conditional_payroll,
)


@pytest.fixture
def conditional_inputs(e2e_inputs):
    # Reutiliser les documents synthetiques DS3 existants.
    inputs, _, _ = deepcopy(e2e_inputs)

    request = inputs["request"]
    documents = inputs["ds3_documents"]
    document = documents[0]
    response = document["response"]

    document_id = response["document_id"]
    subject_id = document["subject_id"]

    evidence_id = document["document_links"][document_id]

    evidence = next(
        item for item in request["evidence"]
        if item["evidence_id"] == evidence_id
    )

    # Charger les deux hypotheses salariales originales.
    path = (
        Path(__file__).parent
        / "fixtures"
        / "ds1_conditional_handoff_v0.json"
    )

    bundle = json.loads(path.read_text(encoding="utf-8"))

    exchanges = bundle["ds5_exchanges"]
    context = bundle["conditional_payroll_context"]

    # Aligner uniquement les identifiants de la fixture synthetique.
    for exchange in exchanges:
        exchange["case_id"] = request["case_id"]

    context.update(
        case_id=request["case_id"],
        document_id=document_id,
        subject_id=subject_id,
        evidence_id=evidence_id,
        source_request_id=response["request_id"],
        source_reference=evidence["source"],
        case_reference_date=(
            request.get("reference_date")
            or context["case_reference_date"]
        ),
    )

    # Reconstruire les references depuis les citations DS3 originales.
    context["documentary_provenance"] = [
        {
            "citation_id": item["citation_id"],
            "document_id": item["document_id"],
            "page": item["page"],
        }
        for item in response["citations"]
        if type(item.get("page")) is int and item["page"] >= 1
    ]

    assert context["documentary_provenance"]

    # Aligner le nom du sujet synthetique sur le document original.
    party = next(
        item for item in request["parties"]
        if item["party_id"] == subject_id
    )

    party["name"] = (
        response["result"]["fields"]["employee_name"]["value"]
    )

    # Declarer les deux associations documentaires de test.
    manifest = {
        "correlation_version": "ds4_salary_correlation.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "associations": [
            {
                "ds5_request_id": exchange["request"]["request_id"],
                "association_mode": "document_linked",
                "subject_id": subject_id,
                "document_ids": [document_id],
            }
            for exchange in exchanges
        ],
    }

    correlation = validate_salary_correlation(
        request=request,
        ds3_documents=documents,
        ds5_exchanges=exchanges,
        correlation_manifest=manifest,
    )

    # Simuler une reference backend independante.
    salary_decision = {
        "provider_response_version":
            "ds4_salary_correlation_provider.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "associations_current": True,
        "correlation_manifest": deepcopy(manifest),
        "expected_correlation_sha256":
            canonical_fingerprint(correlation),
    }

    resolution = resolve_salary_correlation(
        request=request,
        ds3_documents=documents,
        ds5_exchanges=exchanges,
        correlation_provider=lambda **scope: deepcopy(salary_decision),
    )

    # Figer les empreintes avant les futures mutations de test.
    decision = {
        "provider_response_version":
            "ds4_conditional_payroll_provider.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "context_current": True,
        "expected_context_sha256":
            canonical_fingerprint(context),
        "expected_salary_correlation_sha256":
            resolution["correlation_sha256"],
        "expected_request_sha256":
            canonical_fingerprint(request),
    }

    args = {
        "request": request,
        "ds3_documents": documents,
        "ds5_exchanges": exchanges,
        "conditional_context": context,
        "salary_resolution": resolution,
    }

    return args, decision


def test_conditional_backend_resolution(conditional_inputs):
    # Qualifier la resolution sans authentification reelle.
    args, decision = conditional_inputs
    before = deepcopy(args)
    calls = []

    stored = deepcopy(decision)

    def provider(**scope):
        calls.append(deepcopy(scope))
        return deepcopy(stored)

    result = resolve_conditional_payroll(
        **args,
        conditional_provider=provider,
    )

    assert result["backend_trust_checks_passed"] is True
    assert result["independent_reference_matched"] is True

    validation = result["validation"]

    assert validation["scenario_count"] == 2
    assert validation["document_evidence_consistency_validated"] is True
    assert validation["documentary_citation_consistency_validated"] is True

    assert result["conditional_context_authenticated"] is False
    assert result["documentary_provenance_verified"] is False
    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["salary_debt"] is None
    assert result["legal_conclusion"] is None

    assert calls == [{
        "case_id": args["request"]["case_id"],
        "request_id": args["request"]["request_id"],
    }]

    assert args == before

    print("CONDITIONAL SCENARIOS: 2")
    print("DOCUMENT EVIDENCE CONSISTENCY: VALID")
    print("DOCUMENTARY CITATION CONSISTENCY: VALID")
    print("INDEPENDENT DIGEST REFERENCES: MATCHED")
    print("BACKEND PROVIDER SCOPE: VALID")
    print("ORIGINAL INPUT MUTATION: NONE")
    print("LEGAL CONCLUSION: NONE")


@pytest.mark.parametrize("field,value", [
    ("actor_authenticated", False),
    ("actor_authorized", False),
    ("context_current", False),
    ("actor_authenticated", 1),
    ("actor_authorized", "true"),
    ("case_id", "foreign-case"),
    ("request_id", "foreign-request"),
    ("provider_response_version", "invalid"),
    ("expected_context_sha256", "0" * 64),
    ("expected_salary_correlation_sha256", "0" * 64),
    ("expected_request_sha256", "0" * 64),
])
def test_invalid_backend_decision(conditional_inputs, field, value):
    # Refuser toute decision backend incoherente.
    args, decision = conditional_inputs
    decision[field] = value

    with pytest.raises(ValueError):
        resolve_conditional_payroll(
            **args,
            conditional_provider=lambda **scope: deepcopy(decision),
        )


@pytest.mark.parametrize("mutation", [
    lambda c: c.update(subject_id="foreign"),
    lambda c: c.update(evidence_id="foreign"),
    lambda c: c.update(document_id="foreign"),
    lambda c: c.update(source_request_id="foreign"),
    lambda c: c.update(source_reference="foreign"),
    lambda c: c["documentary_provenance"][0].update(
        citation_id="foreign"),
    lambda c: c["documentary_provenance"][0].update(
        page=999),
    lambda c: c["declared_issues"].append("Modified"),
    lambda c: c.update(case_reference_date="2027-01-01"),
    lambda c: c.update(salary_claim="1000.000"),
])
def test_modified_conditional_context(conditional_inputs, mutation):
    # Conserver la reference backend originale avant la manipulation.
    args, decision = conditional_inputs

    mutation(args["conditional_context"])
    before = deepcopy(args)

    with pytest.raises(ValueError):
        resolve_conditional_payroll(
            **args,
            conditional_provider=lambda **scope: deepcopy(decision),
        )

    assert args == before


def test_missing_conditional_provider(conditional_inputs):
    # Aucun fallback vers les declarations du client.
    args, _ = conditional_inputs

    with pytest.raises(ValueError):
        resolve_conditional_payroll(**args)


def test_backend_failure(conditional_inputs):
    # Refuser une indisponibilite du fournisseur.
    args, _ = conditional_inputs

    def provider(**scope):
        raise RuntimeError("Simulated backend failure")

    with pytest.raises(ValueError):
        resolve_conditional_payroll(
            **args,
            conditional_provider=provider,
        )


def test_modified_salary_resolution(conditional_inputs):
    # Refuser une correlation dont l'empreinte a ete modifiee.
    args, decision = conditional_inputs
    args["salary_resolution"]["correlation_sha256"] = "0" * 64

    with pytest.raises(ValueError):
        resolve_conditional_payroll(
            **args,
            conditional_provider=lambda **scope: deepcopy(decision),
        )


def test_modified_document_link(conditional_inputs):
    # Refuser une association vers une autre piece justificative.
    args, decision = conditional_inputs
    context = args["conditional_context"]

    document = next(
        item for item in args["ds3_documents"]
        if item["response"]["document_id"] == context["document_id"]
    )

    document["document_links"][context["document_id"]] = "foreign"

    with pytest.raises(ValueError):
        resolve_conditional_payroll(
            **args,
            conditional_provider=lambda **scope: deepcopy(decision),
        )



@pytest.mark.parametrize("name", [
    "Foreign Employee",
    "Ahmed Salah",
    "",
    None,
])
def test_documentary_identity_mismatch(conditional_inputs, name):
    # Refuser une identite differente ou absente.
    args, decision = conditional_inputs

    subject_id = args["conditional_context"]["subject_id"]

    party = next(
        item for item in args["request"]["parties"]
        if item["party_id"] == subject_id
    )

    party["name"] = name

    # Recalculer la reference de test pour isoler le controle d'identite.
    decision["expected_request_sha256"] = canonical_fingerprint(
        args["request"]
    )

    with pytest.raises(
        ValueError,
        match="Conditional documentary identity mismatch",
    ):
        resolve_conditional_payroll(
            **args,
            conditional_provider=lambda **scope: deepcopy(decision),
        )


def test_normalized_documentary_identity(conditional_inputs):
    # Accepter uniquement les differences de casse et d'espacement.
    args, decision = conditional_inputs

    subject_id = args["conditional_context"]["subject_id"]

    party = next(
        item for item in args["request"]["parties"]
        if item["party_id"] == subject_id
    )

    party["name"] = "  AHMED   BEN SALAH  "

    decision["expected_request_sha256"] = canonical_fingerprint(
        args["request"]
    )

    result = resolve_conditional_payroll(
        **args,
        conditional_provider=lambda **scope: deepcopy(decision),
    )

    validation = result["validation"]

    assert validation[
        "documentary_identity_consistency_validated"
    ] is True

    assert validation[
        "employee_identity_authenticated"
    ] is False

    print("NORMALIZED DOCUMENTARY IDENTITY: VALID")
    print("EMPLOYEE AUTHENTICATION CLAIM: NONE")


def test_business_conflicts_exposed_after_trusted_resolution(
    conditional_inputs,
):
    # Verifier que des empreintes valides ne masquent pas les conflits.
    args, decision = conditional_inputs
    before = deepcopy(args)

    result = resolve_conditional_payroll(
        **args,
        conditional_provider=lambda **scope: deepcopy(decision),
    )

    assert result["backend_trust_checks_passed"] is True
    assert result["independent_reference_matched"] is True

    validation = result["validation"]

    assert validation["business_assessment_performed"] is True
    assert validation["no_detected_documentary_conflict"] is False

    business = validation["business_assessment"]

    assert business["no_detected_documentary_conflict"] is False
    assert len(business["assessments"]) == 2

    # Verifier les conflits pour chaque hypothese professionnelle.
    for assessment in business["assessments"]:
        assert set(assessment["blocking_parameters"]) == {
            "salaire_base_imprime",
            "regime_heures",
        }

        assert assessment[
            "no_detected_documentary_conflict"
        ] is False

        assert assessment["prime_classification_verified"] is False

    # Ne jamais transformer la resolution en validation juridique.
    assert validation["human_confirmation_verified"] is False
    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["salary_debt"] is None
    assert result["legal_conclusion"] is None

    assert args == before

    print("TRUST REFERENCES: MATCHED")
    print("BUSINESS CONFLICTS: EXPOSED")
    print("BOTH CONDITIONAL SCENARIOS: ASSESSED")
    print("HUMAN CONFIRMATION CLAIM: NONE")
    print("AUTOMATIC LEGAL CONCLUSION: NONE")
    print("ORIGINAL INPUT MUTATION: NONE")
