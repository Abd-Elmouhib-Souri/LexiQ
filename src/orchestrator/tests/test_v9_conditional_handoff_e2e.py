"""V9 conditional integration from DS1 documentary preparation."""

from copy import deepcopy
import json
from pathlib import Path
from time import time

import pytest

from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR
from src.document_intelligence.service import handle_request
from src.document_intelligence.tests.test_document_intelligence_gemini import (
    _perfect_client,
)
from src.orchestrator.card_repository import MockCardRepository
from src.orchestrator.case_integration import CaseIntegrationWorkflow
from src.orchestrator.models import ActiveContext, CardType, UserIdentity
from src.orchestrator.audit import AuditTrail
from src.orchestrator.strict_ds4_backend import AuthenticatedSession


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def conditional_preparation(tmp_path):
    """Prepare DS3-02 without altering the original PDF or extraction."""

    scenario = json.loads(
        (ROOT / "data/mock_cards/orchestrator_case_e2e_demo.json")
        .read_text(encoding="utf-8")
    )

    card = deepcopy(scenario["card"])
    data = card["data"]
    document = data["documents"][0]

    case_id = card["card_id"]
    document_id = document["document_id"]

    # Adapter uniquement la carte synthetique au nouveau document.
    document["file_name"] = "paie_fictive_02_tampon.pdf"
    document["label"] = "Fiche fictive avril 2026"

    for party in data["parties"]:
        if party["party_id"] == scenario["subject_id"]:
            party["name"] = "Mouna Ben Ali"

    for event in data["events"]:
        event["date"] = "2026-04-01"
        event["description"] = (
            "Periode avril 2026 du bulletin fictif DS3-02."
        )

    # Ne pas reutiliser une citation appartenant au document DS3-01.
    # Recuperer une citation issue du document fictif original DS3-02.
    from src.document_intelligence.tests.test_document_intelligence_gemini import _run

    extracted = _run(
        "DS3-02",
        _perfect_client("DS3-02"),
    )

    assert extracted["status"] == "ok"

    period = extracted["result"]["fields"]["period_start"]

    assert period["value"] == "2026-04-01"

    citation = next(
        item for item in extracted["citations"]
        if item["citation_id"] == period["citation_id"]
    )

    assert citation["excerpt"].strip()

    # Construire la reference documentaire attendue par DS1.
    for evidence in data["evidence"]:
        evidence["citation"] = {
            "citation_id": citation["citation_id"],
            "page": citation["page"],
            "excerpt": citation["excerpt"],
        }

    legal_request = deepcopy(scenario["legal_request"])
    legal_request["reference_date"] = "2026-04-30"
    legal_request["sector"] = "construction_metallique"

    # Copier le PDF original sans modifier son contenu.
    original = DOCS_DIR / document["file_name"]

    target = (
        tmp_path / "cards" / case_id / "documents"
        / document_id / document["file_name"]
    )

    target.parent.mkdir(parents=True)
    target.write_bytes(original.read_bytes())

    assert target.read_bytes() == original.read_bytes()

    actor = UserIdentity(
        "org-demo",
        "test-user",
        "lawyer",
        frozenset({case_id}),
    )

    context = ActiveContext(
        "org-demo",
        case_id,
        CardType.CASE,
        {
            "document_id": document_id,
            "document_file_name": document["file_name"],
            "document_mime_type": document["mime_type"],
            "document_storage_ref": document["storage_ref"],
        },
    )

    repository = MockCardRepository.from_payload([card])

    auth = AuthenticatedSession(
        actor,
        "v9-ds302-preparation-session",
        time() + 1800,
    )

    calls = []

    # Utiliser le service DS3 avec un client Gemini simule.
    def ds3(request):
        calls.append("ds3")

        return handle_request(
            request,
            storage_root_dir=tmp_path,
            client=_perfect_client("DS3-02"),
        )

    def ds2(*args, **kwargs):
        pytest.fail("DS2 must not run before confirmation")

    flow = CaseIntegrationWorkflow(
        ds3=ds3,
        ds2=ds2,
        audit=AuditTrail(),
    )

    common = {
        "actor": actor,
        "context": context,
        "repository": repository,
    }

    prepared = flow.prepare(
        **common,
        subject_id=scenario["subject_id"],
        evidence_id=scenario["evidence_id"],
        legal_request=legal_request,
        language="fr",
        authenticated_session=auth,
    )

    return flow, prepared, common, auth, calls


def test_v9_conditional_document_preparation(
    conditional_preparation,
):
    flow, prepared, common, auth, calls = conditional_preparation

    assert prepared["status"] == "pending_confirmation"

    session = flow._sessions[prepared["review_id"]]
    response = session["raw_ds3"]
    fields = response["result"]["fields"]

    # Verifier les valeurs reellement extraites.
    expected = {
        "employee_name": "Mouna Ben Ali",
        "period_start": "2026-04-01",
        "period_end": "2026-04-30",
        "hire_date": "2015-02-15",
        "category": "4",
        "grade": "5",
        "work_hours_regime": "40",
        "pay_mode": "mensuel",
        "base_salary": "612.450",
    }

    for name, value in expected.items():
        assert str(fields[name]["value"]) == value
        assert fields[name]["unreadable_reason"] is None

    assert session["preparation_session"] == auth
    assert calls == ["ds3"]

    assert all(
        fact["user_confirmed"] is False
        for fact in prepared["facts"]
    )

    assert any(
        fact["selectable"]
        for fact in prepared["facts"]
    )


from datetime import date
from decimal import Decimal, ROUND_DOWN

from src.track_b_accounting.contract.handler import handle
from src.orchestrator.strict_ds4_conditional_plan import (
    validate_server_conditional_plan,
)
from src.track_a_legal.v1_conditional_payroll_context import (
    validate_conditional_payroll_context,
)


@pytest.fixture
def conditional_execution_plan(conditional_preparation):
    """Build independent synthetic server references from DS3 originals."""

    flow, prepared, common, auth, calls = conditional_preparation

    session = flow._sessions[prepared["review_id"]]

    request = session["request"]
    response = session["raw_ds3"]
    fields = response["result"]["fields"]

    before = deepcopy(response)

    # Charger le modele conditionnel deja qualifie.
    bundle = json.loads(
        (
            ROOT
            / "src/track_a_legal/tests/fixtures"
            / "ds1_conditional_handoff_v0.json"
        ).read_text(encoding="utf-8")
    )

    context = deepcopy(bundle["conditional_payroll_context"])

    case_id = request["case_id"]
    request_id = request["request_id"]
    document_id = response["document_id"]

    # Aligner les references sur le dossier reellement prepare.
    context.update({
        "case_id": case_id,
        "document_id": document_id,
        "subject_id": prepared["subject_id"],
        "evidence_id": session["evidence_id"],
        "source_request_id": request_id,
        "case_reference_date": request["reference_date"],
        # Utiliser la reference de preuve construite par DS1.
        "source_reference": next(
            item["source"]
            for item in request["evidence"]
            if item["evidence_id"] == session["evidence_id"]
        ),
    })

    # Controler la reference documentaire issue de DS1.
    evidence = next(
        item for item in request["evidence"]
        if item["evidence_id"] == context["evidence_id"]
    )

    assert context["source_reference"] == evidence["source"]
    assert context["source_reference"].startswith("case://")

    # Reconstruire la provenance depuis les citations originales.
    context["documentary_provenance"] = [
        {
            "citation_id": item["citation_id"],
            "document_id": item["document_id"],
            "page": item["page"],
        }
        for item in response["citations"]
    ]

    # Calculer l anciennete a la date de debut de periode.
    hire = date.fromisoformat(fields["hire_date"]["value"])
    reference = date.fromisoformat(fields["period_start"]["value"])

    years = reference.year - hire.year
    anniversary = hire.replace(year=hire.year + years)

    if anniversary > reference:
        years -= 1
        anniversary = hire.replace(year=hire.year + years)

    following = anniversary.replace(year=anniversary.year + 1)

    seniority = (
        Decimal(years)
        + Decimal((reference - anniversary).days)
        / Decimal((following - anniversary).days)
    ).quantize(
        Decimal("0.000001"),
        rounding=ROUND_DOWN,
    )

    # Mapper explicitement les primes du document DS3-02.
    prime_codes = {
        "Prime de transport": "prime_transport",
        "Prime de rendement": "prime_rendement",
    }

    primes = [
        {
            "code": prime_codes[item["label"]],
            "montant": item["amount"],
        }
        for item in response["result"]["pay_lines"]
    ]

    exchanges = []
    associations = []

    for hypothesis in context["scenarios"]:
        population = hypothesis["scenario_id"]

        salary_id = f"{request_id}-{population}"

        hypothesis["request_id"] = salary_id

        # Conserver les hypotheses professionnelles explicites.
        salary_request = {
            "contract_version": "track_b.v1",
            "request_id": salary_id,
            "operation": "rapport_conformite",
            "lang": "fr",
            "params": {
                "secteur": "METALLURGIE_BATIMENT",
                "population": population,
                "date": fields["period_start"]["value"],
                "categorie": fields["category"]["value"],
                "degre": fields["grade"]["value"],
                "regime_heures": int(
                    fields["work_hours_regime"]["value"]
                ),
                "mode_paie": fields["pay_mode"]["value"],
                "salaire_base_imprime": (
                    fields["base_salary"]["value"]
                ),
                "anciennete_annees": float(seniority),
                "champs_illisibles": {
                    "sous_categorie": (
                        fields["sub_category"]["unreadable_reason"]
                    ),
                },
                "documents_fournis": ["fiche_de_paie"],
                "primes_imprimees": deepcopy(primes),
                "origines": {
                    "secteur": "utilisateur",
                    "population": "utilisateur",
                },
            },
        }

        # Executer le veritable moteur DS5.
        salary_response = handle(salary_request)

        assert salary_response["status"] == "ok"

        exchanges.append({
            "case_id": case_id,
            "request": salary_request,
            "response": salary_response,
        })

        associations.append({
            "ds5_request_id": salary_id,
            "association_mode": "document_linked",
            "subject_id": prepared["subject_id"],
            "document_ids": [document_id],
        })

    # Construire le plan serveur conditionnel.
    plan = {
        "expected_ds3_document_ids": [document_id],
        "expected_ds5_request_ids": [
            item["request"]["request_id"]
            for item in exchanges
        ],
        "correlation_manifest": {
            "correlation_version": "ds4_salary_correlation.v1",
            "case_id": case_id,
            "request_id": request_id,
            "associations": associations,
        },
        "conditional_context_required": True,
        "conditional_payroll_context": context,
    }

    assert response == before

    return plan, exchanges


def test_v9_conditional_execution_plan(
    conditional_execution_plan,
):
    plan, exchanges = conditional_execution_plan

    before = deepcopy(plan)

    validated = validate_server_conditional_plan(plan)

    assert validated == plan
    assert validated["conditional_context_required"] is True

    context = validated["conditional_payroll_context"]

    # Valider le contexte avec le composant DS4 V4.
    result = validate_conditional_payroll_context(
        case_id=context["case_id"],
        exchanges=exchanges,
        context=context,
    )

    assert result == context
    assert len(exchanges) == 2

    assert {
        exchange["request"]["params"]["population"]
        for exchange in exchanges
    } == {"admin_tech", "execution"}

    for exchange in exchanges:
        params = exchange["request"]["params"]

        assert params["salaire_base_imprime"] == "612.450"
        assert params["regime_heures"] == 40

    assert context["salary_claim"] is None
    assert context["legal_conclusion"] is None
    assert context["unit_conversion_performed"] is False

    assert plan == before


from src.orchestrator.strict_ds4_backend import (
    MemoryExecutionStore,
)


@pytest.fixture
def conditional_registered_execution(
    conditional_preparation,
    conditional_execution_plan,
):
    """Register the conditional execution through the actual DS1 handoff."""

    flow, prepared, common, auth, calls = conditional_preparation
    plan, exchanges = conditional_execution_plan

    original_plan = deepcopy(plan)
    original_exchanges = deepcopy(exchanges)

    store = MemoryExecutionStore()

    # Indexer les echanges salariaux par identifiant officiel.
    indexed = {
        item["request"]["request_id"]: deepcopy(item)
        for item in exchanges
    }

    loaded = []

    # Fournisseur independant du plan serveur synthetique.
    def load_plan(**kwargs):
        return deepcopy(plan)

    # Charger uniquement les echanges DS5 autorises par le plan.
    def load_salary_exchange(**kwargs):
        request_id = kwargs["request_id"]

        assert request_id in indexed

        loaded.append(request_id)

        return deepcopy(indexed[request_id])

    selected = [
        fact["fact_id"]
        for fact in prepared["facts"]
        if fact["selectable"]
    ]

    assert selected

    # Confirmer les faits et enregistrer via le vrai handoff DS1.
    registration = flow.register_strict_execution(
        context=common["context"],
        repository=common["repository"],
        authenticated_session=auth,
        review_id=prepared["review_id"],
        confirmed_fact_ids=selected,
        confirm_document_link=True,
        load_plan=load_plan,
        load_salary_exchange=load_salary_exchange,
        execution_store=store,
    )

    assert registration["status"] == (
        "registered_for_strict_execution"
    )

    # Charger le snapshot construit par DS1 lui-meme.
    record = store.load(
        organization_id=auth.actor.organization_id,
        case_id=registration["case_id"],
        request_id=registration["request_id"],
    )

    assert record is not None

    # Verifier la conservation des sources originales.
    assert plan == original_plan
    assert exchanges == original_exchanges

    assert sorted(loaded) == sorted(
        plan["expected_ds5_request_ids"]
    )

    assert calls == ["ds3"]

    return (
        registration,
        record,
        store,
        auth,
        plan,
        exchanges,
    )


def test_v9_conditional_handoff_registration(
    conditional_registered_execution,
):
    (
        registration,
        record,
        store,
        auth,
        plan,
        exchanges,
    ) = conditional_registered_execution

    # Verifier la liaison entre session initiale et snapshot serveur.
    assert record.session_id == auth.session_id
    assert record.expires_at <= auth.expires_at
    assert record.revoked is False

    assert record.owner == (
        auth.actor.organization_id,
        auth.actor.user_id,
        auth.actor.role,
    )

    # Verifier la conservation de la politique conditionnelle.
    assert record.conditional_context_required is True

    assert record.inputs["conditional_payroll_context"] == (
        plan["conditional_payroll_context"]
    )

    assert record.correlation_manifest == (
        plan["correlation_manifest"]
    )

    # Verifier les echanges salariaux originaux.
    stored_exchanges = {
        item["request"]["request_id"]: item
        for item in record.inputs["ds5_exchanges"]
    }

    assert len(stored_exchanges) == 2

    for exchange in exchanges:
        salary_id = exchange["request"]["request_id"]

        assert stored_exchanges[salary_id] == exchange

    # Verifier les associations documentaires.
    documents = record.inputs["ds3_documents"]

    assert len(documents) == 1
    assert documents[0]["review_mode"] == "reviewed"

    # Aucune exposition publique des donnees internes.
    assert "conditional_payroll_context" not in registration
    assert "session_id" not in registration

    context = record.inputs["conditional_payroll_context"]

    assert context["legal_conclusion"] is None
    assert context["salary_claim"] is None
    assert context["use_as_established_legal_fact"] is False


from src.orchestrator.strict_ds4_backend import TrustedDS4Backend


def test_v9_complete_conditional_prepared_pipeline(
    conditional_registered_execution,
):
    """Execute actual DS4 using the snapshot registered by DS1."""

    (
        registration,
        record,
        store,
        auth,
        plan,
        exchanges,
    ) = conditional_registered_execution

    original_record = deepcopy(record)

    calls = []

    # Simuler les controles externes, sans contourner le backend.
    def authenticate():
        return auth

    def authorize(actor, case_id, request_id):
        return (
            actor == auth.actor
            and case_id == registration["case_id"]
            and request_id == registration["request_id"]
        )

    def retrieval(*args, **kwargs):
        calls.append("ds2")
        pytest.fail("PREPARED execution must not invoke DS2 retrieval")

    # Utiliser le snapshot reellement enregistre par DS1.
    backend = TrustedDS4Backend(
        case_id=registration["case_id"],
        request_id=registration["request_id"],
        authenticate=authenticate,
        authorize=authorize,
        load_record=store.load,
        retrieval=retrieval,
    )

    # Executer les veritables validateurs et generateurs DS4.
    result = backend.run(live=False)

    assert result["pipeline_status"] == "preparatory"
    assert result["coverage_validated"] is True

    assert result["business_preflight_context"][
        "preflight_validated"
    ] is True

    s7 = result["deliverable_s7"]
    s8 = result["report_s8"]

    expected = plan["conditional_payroll_context"]

    # Verifier la conservation du contexte conditionnel dans S7 et S8.
    for report in (s7, s8):

        context = report["conditional_payroll_context"]

        assert context == expected

        assert context["legal_conclusion"] is None
        assert context["salary_claim"] is None

        assert context["unit_conversion_performed"] is False
        assert context["use_as_established_legal_fact"] is False

        assert report["lawyer_validated"] is False
        assert report["legal_conclusion"] is None

        assert {
            item["scenario_id"]
            for item in context["scenarios"]
        } == {"admin_tech", "execution"}

        # Preserver les reserves juridiques des deux hypotheses.
        for scenario in context["scenarios"]:
            assert {
                item["code"]
                for item in scenario["report_reservations"]
            } == {
                "GRID_APPLICABILITY_UNVERIFIED",
                "SMIG_SUBSEQUENT_REVALUATIONS_UNVERIFIED",
            }

    # Verifier la coherence entre les deux livrables.
    for field in (
        "ds3_document_context",
        "ds5_salary_context",
        "conditional_payroll_context",
    ):
        assert s7[field] == s8[field]

    # Aucune conclusion ou authentification officielle automatique.
    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None

    # Le mode PREPARED ne doit declencher aucune recherche DS2.
    assert calls == []

    # Verifier l integrite du snapshot serveur apres execution.
    saved = store.load(
        organization_id=auth.actor.organization_id,
        case_id=registration["case_id"],
        request_id=registration["request_id"],
    )

    assert saved == original_record
    assert record == original_record


from src.legal_retrieval.contract.handler import handle as ds2_handle


def test_v9_complete_conditional_live_pipeline(
    conditional_registered_execution,
):
    """Execute the registered DS1 snapshot with actual DS2 retrieval."""

    (
        registration,
        record,
        store,
        auth,
        plan,
        exchanges,
    ) = conditional_registered_execution

    original_record = deepcopy(record)

    calls = []
    responses = []

    def authenticate():
        return auth

    def authorize(actor, case_id, request_id):
        return (
            actor == auth.actor
            and case_id == registration["case_id"]
            and request_id == registration["request_id"]
        )

    # Appeler le vrai moteur DS2 sans modifier sa reponse.
    def retrieval(request, *, live):
        assert live is True

        assert request == record.inputs["ds2_request"]

        before = deepcopy(request)

        response = ds2_handle(request, live=True)

        assert request == before
        assert response["request_id"] == request["request_id"]
        assert response["mode"] == "live"
        assert response["computed_by"] == "legal_retrieval.search.live"

        calls.append(deepcopy(request))
        responses.append(deepcopy(response))

        return response

    backend = TrustedDS4Backend(
        case_id=registration["case_id"],
        request_id=registration["request_id"],
        authenticate=authenticate,
        authorize=authorize,
        load_record=store.load,
        retrieval=retrieval,
    )

    # Executer le parcours LIVE strict.
    result = backend.run(live=True)

    assert len(calls) == 1
    assert len(responses) == 1

    assert result["pipeline_status"] == "preparatory"
    assert result["coverage_validated"] is True

    assert result["business_preflight_context"][
        "preflight_validated"
    ] is True

    assert result["execution_scope"] == "configured_ds2_retrieval"
    assert result["ds2_retrieval_provider_invoked"] is True

    # Conserver la semantique officielle du mode configure.
    assert result["ds2_live_execution_performed"] is False

    s7 = result["deliverable_s7"]
    s8 = result["report_s8"]

    expected = plan["conditional_payroll_context"]

    for report in (s7, s8):

        context = report["conditional_payroll_context"]

        assert context == expected

        assert context["legal_conclusion"] is None
        assert context["salary_claim"] is None

        assert context["unit_conversion_performed"] is False
        assert context["use_as_established_legal_fact"] is False

        assert report["lawyer_validated"] is False
        assert report["legal_conclusion"] is None

        for scenario in context["scenarios"]:
            assert {
                item["code"]
                for item in scenario["report_reservations"]
            } == {
                "GRID_APPLICABILITY_UNVERIFIED",
                "SMIG_SUBSEQUENT_REVALUATIONS_UNVERIFIED",
            }

    # Verifier la coherence documentaire et salariale.
    for field in (
        "ds3_document_context",
        "ds5_salary_context",
        "conditional_payroll_context",
    ):
        assert s7[field] == s8[field]

    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None

    # Verifier la preservation du snapshot serveur original.
    saved = store.load(
        organization_id=auth.actor.organization_id,
        case_id=registration["case_id"],
        request_id=registration["request_id"],
    )

    assert saved == original_record
    assert record == original_record

    # Verifier l idempotence sans nouvelle recherche DS2.
    assert backend.run(live=True) == result
    assert len(calls) == 1

    # Afficher les diagnostics reels de DS2.
    print("ACTUAL DS2 MODE:", responses[0]["mode"])
    print("ACTUAL DS2 STATUS:", responses[0].get("status"))
    print("ACTUAL DS2 RESPONSE KEYS:", sorted(responses[0]))
    print("DS2 CALL COUNT:", len(calls))
    print("EXECUTION SCOPE:", result["execution_scope"])


from dataclasses import replace

from src.orchestrator.strict_ds4_backend import BackendTrustError


@pytest.mark.parametrize("scenario", [
    "foreign_session",
    "foreign_user",
    "foreign_organization",
    "foreign_role",
    "expired_session",
    "expired_record",
    "revoked_record",
    "authorization_denied",
    "unauthorized_case",
])
def test_v9_complete_handoff_security_denial(
    conditional_registered_execution,
    scenario,
):
    """Reject unauthorized execution before any DS2 retrieval."""

    (
        registration,
        record,
        store,
        auth,
        plan,
        exchanges,
    ) = conditional_registered_execution

    original_record = deepcopy(record)

    current_auth = auth
    current_record = deepcopy(record)
    authorized = True

    # Simuler les violations des controles de securite externes.
    if scenario == "foreign_session":
        current_auth = replace(
            auth,
            session_id="foreign-session",
        )

    elif scenario == "foreign_user":
        current_auth = replace(
            auth,
            actor=replace(
                auth.actor,
                user_id="foreign-user",
            ),
        )

    elif scenario == "foreign_organization":
        current_auth = replace(
            auth,
            actor=replace(
                auth.actor,
                organization_id="foreign-organization",
            ),
        )

    elif scenario == "foreign_role":
        current_auth = replace(
            auth,
            actor=replace(
                auth.actor,
                role="foreign-role",
            ),
        )

    elif scenario == "expired_session":
        current_auth = replace(
            auth,
            expires_at=time() - 1,
        )

    elif scenario == "expired_record":
        current_record = replace(
            current_record,
            expires_at=time() - 1,
        )

    elif scenario == "revoked_record":
        current_record = replace(
            current_record,
            revoked=True,
        )

    elif scenario == "authorization_denied":
        authorized = False

    elif scenario == "unauthorized_case":
        current_auth = replace(
            auth,
            actor=replace(
                auth.actor,
                authorized_card_ids=frozenset(),
            ),
        )

    calls = []

    def retrieval(*args, **kwargs):
        calls.append("ds2")

        pytest.fail(
            "Unauthorized execution must never invoke DS2"
        )

    # Utiliser le vrai backend avec le snapshot issu du handoff.
    backend = TrustedDS4Backend(
        case_id=registration["case_id"],
        request_id=registration["request_id"],
        authenticate=lambda: current_auth,
        authorize=lambda **kwargs: authorized,
        load_record=lambda **kwargs: deepcopy(current_record),
        retrieval=retrieval,
    )

    # Les deux modes doivent refuser une execution non autorisee.
    for live in (False, True):

        with pytest.raises(BackendTrustError):
            backend.run(live=live)

    assert calls == []

    # Verifier que les tentatives ne modifient pas le stockage original.
    saved = store.load(
        organization_id=auth.actor.organization_id,
        case_id=registration["case_id"],
        request_id=registration["request_id"],
    )

    assert saved == original_record
    assert record == original_record
