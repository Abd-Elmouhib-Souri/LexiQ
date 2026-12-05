"""Positive conditional payroll qualification with rebuilt fixtures."""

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
)


@pytest.fixture
def coherent_e2e_inputs(pipeline_inputs):
    """Rebuild all documentary references from coherent synthetic data."""

    source = deepcopy(pipeline_inputs)
    response = source["ds3_response"]
    fields = response["result"]["fields"]

    # Corriger les valeurs a la source de la fixture synthetique.
    fields["base_salary"]["value"] = "500.000"
    fields["work_hours_regime"]["value"] = "48"
    fields["work_hours_regime"]["unreadable_reason"] = None

    citations = {
        item["citation_id"]: item
        for item in response["citations"]
    }

    # Reconstruire les extraits documentaires synthetiques.
    citations["p1_l8"]["excerpt"] = "Salaire de base : 500.000 TND"
    citations["p1_l7"]["excerpt"] = (
        "Mode de paie : mensuel - Regime : 48 h/semaine"
    )

    # Reutiliser les constructeurs existants dans leur ordre reel.
    context_data = context_inputs.__wrapped__(source)

    request = context_data[0]

    request["parties"][0]["name"] = (
        fields["employee_name"]["value"]
    )

    multi_data = multi_context_inputs.__wrapped__(
        context_data
    )

    reviewed_data = multi_reviewed_inputs.__wrapped__(
        multi_data
    )

    mixed_data = mixed_inputs.__wrapped__(
        multi_data,
        reviewed_data,
    )

    e2e_data = e2e_inputs.__wrapped__(
        mixed_data
    )

    # Reconstruire les correlations et empreintes conditionnelles.
    args, decision = conditional_inputs.__wrapped__(
        e2e_data
    )

    reviews = deepcopy(e2e_data[2])

    return args, decision, reviews


def test_rebuilt_conditional_fixture(coherent_e2e_inputs):
    args, decision, reviews = coherent_e2e_inputs

    before = deepcopy(coherent_e2e_inputs)

    context = args["conditional_context"]

    document = next(
        item for item in args["ds3_documents"]
        if item["response"]["document_id"] == context["document_id"]
    )

    assert document["review_mode"] == "reviewed"

    review_id = document["review_scope"]["review_id"]

    assert review_id in reviews

    # Executer les veritables composants conditionnels.
    resolution = resolve_conditional_payroll(
        **args,
        conditional_provider=lambda **scope: deepcopy(decision),
    )

    authorization = authorize_conditional_deliverables(
        resolution=resolution,
        case_id=args["request"]["case_id"],
        request_id=args["request"]["request_id"],
    )

    assert resolution["validation"][
        "no_detected_documentary_conflict"
    ] is True

    assert authorization["preliminary_generation_allowed"] is True

    assert authorization["human_confirmation_verified"] is False
    assert authorization["lawyer_validated"] is False
    assert authorization["legal_conclusion"] is None
    assert authorization["salary_debt"] is None

    assert coherent_e2e_inputs == before

    print("SYNTHETIC DOCUMENTARY VALUES: COHERENT")
    print("DOCUMENTARY CITATIONS: REBUILT")
    print("DOCUMENTARY FACTS: REBUILT")
    print("REVIEW REFERENCES: REBUILT")
    print("SALARY CORRELATION: REBUILT")
    print("CONDITIONAL AUTHORIZATION: PASSED")
    print("ORIGINAL INPUT MUTATION: NONE")


from src.track_a_legal.v1_e2e_orchestrator import (
    StrictDS4E2EOrchestrator,
)
from src.track_a_legal.v1_e2e_safe_execution import (
    execute_e2e_safely,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)
from src.track_a_legal.tests.test_v1_ds3_multi_reviewed_context import (
    make_reference_backend,
)


@pytest.fixture
def positive_backend(coherent_e2e_inputs):
    """Configure independently stored synthetic backend references."""

    args, decision, reviews = deepcopy(coherent_e2e_inputs)

    request = args["request"]
    documents = args["ds3_documents"]
    exchanges = args["ds5_exchanges"]
    context = args["conditional_context"]
    salary = args["salary_resolution"]

    # Reconstruire la couverture exacte des sources.
    coverage = {
        "provider_response_version":
            "ds4_e2e_manifest_provider.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "manifest_current": True,
        "manifest": {
            "manifest_version": "ds4_e2e_coverage.v1",
            "case_id": request["case_id"],
            "request_id": request["request_id"],
            "expected_ds3_document_ids": [
                item["response"]["document_id"]
                for item in documents
            ],
            "expected_ds5_request_ids": [
                item["request"]["request_id"]
                for item in exchanges
            ],
        },
    }

    # Reconstituer la reference de correlation salariale.
    manifest = {
        "correlation_version": "ds4_salary_correlation.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "associations": [
            {
                "ds5_request_id": item["ds5_request_id"],
                "association_mode": item["association_mode"],
                "subject_id": item["subject_id"],
                "document_ids": deepcopy(item["document_ids"]),
            }
            for item in salary["correlation"]["associations"]
        ],
    }

    correlation = {
        "provider_response_version":
            "ds4_salary_correlation_provider.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "associations_current": True,
        "correlation_manifest": manifest,
        "expected_correlation_sha256":
            salary["correlation_sha256"],
    }

    # Figer la politique independante du contexte client.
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

    arguments = {
        "request": request,
        "ds3_documents": documents,
        "ds5_exchanges": exchanges,
        "conditional_payroll_context": context,
    }

    return arguments, coverage, correlation, policy, decision, reviews


def test_positive_prepared_pipeline(positive_backend):

    arguments, coverage, correlation, policy, decision, reviews = (
        deepcopy(positive_backend)
    )

    before = deepcopy(arguments)
    calls = []

    # Les fournisseurs sont simules, pas les validateurs internes.
    def provider(name, reference):
        stored = deepcopy(reference)

        def resolve(**scope):
            assert scope == {
                "case_id": stored["case_id"],
                "request_id": stored["request_id"],
            }

            calls.append(name)

            return deepcopy(stored)

        return resolve

    orchestrator = StrictDS4E2EOrchestrator(
        manifest_provider=provider("coverage", coverage),
        correlation_provider=provider("correlation", correlation),
        conditional_policy_provider=provider("policy", policy),
        conditional_provider=provider("conditional", decision),
        review_verifier=make_reference_backend(reviews),
    )

    # Executer le veritable pipeline PREPARED.
    result = orchestrator.run(**arguments)

    assert result["pipeline_status"] == "preparatory"
    assert result["coverage_validated"] is True

    assert result["business_preflight_context"][
        "preflight_validated"
    ] is True

    expected_context = arguments["conditional_payroll_context"]

    s7 = result["deliverable_s7"]
    s8 = result["report_s8"]

    # Verifier les deux veritables livrables.
    for report in (s7, s8):
        assert report["conditional_payroll_context"] == expected_context
        assert report["lawyer_validated"] is False
        assert report["legal_conclusion"] is None

        assert report["conditional_payroll_context"][
            "salary_claim"
        ] is None

        assert report["conditional_payroll_context"][
            "use_as_established_legal_fact"
        ] is False

    # Verifier l'integrite des contextes S7/S8.
    for field in (
        "ds3_document_context",
        "ds5_salary_context",
        "conditional_payroll_context",
    ):
        assert canonical_fingerprint(s7[field]) == (
            canonical_fingerprint(s8[field])
        )

    assert calls == [
        "coverage",
        "correlation",
        "policy",
        "conditional",
    ]

    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None

    assert arguments == before

    print("REAL E2E PREFLIGHT: PASSED")
    print("REAL DOCUMENTARY REVIEW VALIDATION: PASSED")
    print("REAL CONDITIONAL AUTHORIZATION: PASSED")
    print("REAL DS4 ANALYSIS: EXECUTED")
    print("REAL S7 GENERATION: PASSED")
    print("REAL S8 GENERATION: PASSED")
    print("S7 S8 CONTEXT INTEGRITY: VALID")
    print("AUTOMATIC LEGAL CONCLUSION: NONE")
    print("ORIGINAL INPUT MUTATION: NONE")


from src.track_a_legal.tests.test_v1_e2e_live_pipeline import (
    retrieval_inputs,
)


def test_positive_live_pipeline(
    positive_backend,
    retrieval_inputs,
):
    """Qualify the configured LIVE path through safe execution."""

    arguments, coverage, correlation, policy, decision, reviews = (
        deepcopy(positive_backend)
    )

    ds2_inputs, ds2_response = deepcopy(retrieval_inputs)

    request = arguments["request"]
    ds2_request = ds2_inputs["ds2_request"]

    # Aligner la date juridique et preparer la recuperation DS2.
    ds2_request["reference_date"] = request.get(
        "reference_date"
    )

    request["legal_sources"] = []
    arguments["ds2_request"] = ds2_request

    # Recalculer les references sur la requete avant enrichissement.
    request_digest = canonical_fingerprint(request)

    policy["expected_request_sha256"] = request_digest
    decision["expected_request_sha256"] = request_digest

    # Figer l'autorisation DS2 independante.
    ds2_authorization = {
        "authorization_version":
            "ds4_ds2_retrieval_authorization.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "ds2_request_id": ds2_request["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "authorization_current": True,
        "retrieval_scope_authorized": True,
        "expected_ds4_request_sha256": request_digest,
        "expected_ds2_request_sha256":
            canonical_fingerprint(ds2_request),
    }

    calls = []

    def provider(name, reference):
        stored = deepcopy(reference)

        def resolve(**scope):
            expected = {
                "case_id": stored["case_id"],
                "request_id": stored["request_id"],
            }

            if name == "authorization":
                expected["ds2_request_id"] = (
                    stored["ds2_request_id"]
                )

            assert scope == expected

            calls.append(name)

            return deepcopy(stored)

        return resolve

    # Simuler uniquement la frontiere externe DS2.
    stored_response = deepcopy(ds2_response)

    def retrieval_provider(request, *, live):
        assert live is True
        assert request == ds2_request

        calls.append("ds2")

        return deepcopy(stored_response)

    orchestrator = StrictDS4E2EOrchestrator(
        manifest_provider=provider(
            "coverage", coverage
        ),
        correlation_provider=provider(
            "correlation", correlation
        ),
        conditional_policy_provider=provider(
            "policy", policy
        ),
        conditional_provider=provider(
            "conditional", decision
        ),
        ds2_authorization_provider=provider(
            "authorization", ds2_authorization
        ),
        retrieval_provider=retrieval_provider,
        review_verifier=make_reference_backend(reviews),
    )

    before = deepcopy(arguments)

    # Executer le pipeline LIVE complet via la frontiere securisee.
    safe_result = execute_e2e_safely(
        orchestrator=orchestrator,
        mode="live",
        arguments=arguments,
    )

    # Recuperer le resultat sans supposer le nom de son enveloppe.
    def find_pipeline(value):
        if not isinstance(value, dict):
            return None

        if value.get("pipeline_version") == "ds4_strict_e2e.v1":
            return value

        for child in value.values():
            if isinstance(child, dict):
                found = find_pipeline(child)

                if found is not None:
                    return found

        return None

    result = find_pipeline(safe_result)

    assert result is not None, safe_result
    assert result["pipeline_status"] == "preparatory"

    assert result["execution_scope"] == (
        "configured_ds2_retrieval"
    )

    assert result["ds2_retrieval_provider_invoked"] is True

    assert result["ds2_authorization_context"][
        "backend_trust_checks_passed"
    ] is True

    # Verifier que le controle conditionnel precede DS2.
    assert calls == [
        "coverage",
        "correlation",
        "policy",
        "conditional",
        "authorization",
        "ds2",
    ]

    s7 = result["deliverable_s7"]
    s8 = result["report_s8"]

    expected_context = arguments[
        "conditional_payroll_context"
    ]

    # Verifier la preservation des contextes dans les livrables.
    for report in (s7, s8):
        assert report["conditional_payroll_context"] == (
            expected_context
        )

        assert report["lawyer_validated"] is False
        assert report["legal_conclusion"] is None

    for field in (
        "ds3_document_context",
        "ds5_salary_context",
        "conditional_payroll_context",
    ):
        assert canonical_fingerprint(s7[field]) == (
            canonical_fingerprint(s8[field])
        )

    # Ne pas confondre fournisseur simule et execution LIVE reelle.
    assert result["ds2_live_execution_performed"] is False
    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None

    assert result["ds2_retrieval_context"][
        "automatic_fallback_used"
    ] is False

    assert arguments == before

    print("SAFE LIVE EXECUTION: PASSED")
    print("CONDITIONAL AUTHORIZATION BEFORE DS2: CONFIRMED")
    print("DS2 AUTHORIZATION: PASSED")
    print("CONFIGURED DS2 RETRIEVAL: EXECUTED")
    print("REAL S7 S8 GENERATION: PASSED")
    print("S7 S8 CONTEXT INTEGRITY: VALID")
    print("AUTOMATIC FALLBACK: NONE")
    print("REAL LIVE AUTHENTICATION CLAIM: NONE")
    print("AUTOMATIC LEGAL CONCLUSION: NONE")
    print("ORIGINAL INPUT MUTATION: NONE")
