from copy import deepcopy

import pytest

from src.orchestrator.tests.test_pr89_session_binding import (
    authenticated_dossier,
)

from src.orchestrator.conditional_payroll import (
    attach_conditional_responses,
    build_conditional_ds4_handoff,
)

from src.orchestrator.conditional_payroll_handoff import (
    validate_conditional_ds4_handoff,
)

from src.track_b_accounting.contract.handler import (
    handle as accounting,
)

from src.track_a_legal.v1_conditional_payroll_context import (
    validate_conditional_payroll_context,
)


@pytest.fixture
def joint_accounting_execution(authenticated_dossier):
    # Utiliser une vraie preparation DS1 liee a la session initiale.
    flow, args, calls, session = authenticated_dossier

    args = deepcopy(args)

    # Conserver le depot original de la fixture.
    args["repository"] = authenticated_dossier[1]["repository"]

    args["parameters"]["groupe_transport"].update(
        value="cadres",
        status="confirmed",
    )

    before_calls = deepcopy(calls)

    prepared = flow.prepare_payroll_comparisons(
        **args,
        authenticated_session=session,
    )

    # Aucun appel DS2 ou DS4 pendant la preparation.
    assert calls == before_calls

    original_prepared = deepcopy(prepared)

    # Executer le veritable moteur DS5.
    requests = [
        deepcopy(c["request"])
        for c in prepared["comparisons"]
    ]

    responses = [accounting(r) for r in requests]

    assert all(r["status"] == "ok" for r in responses)

    originals = deepcopy(responses)

    bundle = attach_conditional_responses(
        prepared, responses
    )

    handoff = build_conditional_ds4_handoff(bundle)

    # Verifier les deux frontieres contractuelles.
    assert validate_conditional_ds4_handoff(handoff) == handoff

    context = handoff["conditional_payroll_context"]

    validated = validate_conditional_payroll_context(
        case_id=args["context"].card_id,
        exchanges=handoff["ds5_exchanges"],
        context=context,
    )

    assert validated == context
    assert prepared == original_prepared
    assert responses == originals

    assert [
        e["request"] for e in handoff["ds5_exchanges"]
    ] == requests

    assert [
        e["response"] for e in handoff["ds5_exchanges"]
    ] == originals

    return {
        "flow": flow,
        "args": args,
        "session": session,
        "handoff": handoff,
        "calls": calls,
    }


def test_real_joint_accounting_handoff(
    joint_accounting_execution
):
    handoff = joint_accounting_execution["handoff"]
    context = handoff["conditional_payroll_context"]
    exchanges = handoff["ds5_exchanges"]

    assert context["requires_joint_consumption"] is True
    assert len(exchanges) == 2

    assert {
        e["request"]["params"]["population"]
        for e in exchanges
    } == {"admin_tech", "execution"}

    for scenario, exchange in zip(
        context["scenarios"], exchanges
    ):
        group = scenario["parameter_states"]["groupe_transport"]

        assert group["value"] == "cadres"
        assert group["status"] == "confirmed"

        assessment = scenario["parameter_assessments"][
            "groupe_transport"
        ]

        assert assessment["transmitted_to_ds5"] is False

        assert assessment["verification_status"] == (
            "not_independently_verified"
        )

        for prime in exchange["request"]["params"]["primes_imprimees"]:
            if prime["code"] == "prime_transport":
                assert "groupe" not in prime

        transport = next(
            line
            for line in exchange["response"]["rapport"]["lignes"]
            if line["code"] == "prime_transport"
        )

        assert transport["statut"] == "non_verifiable"
        assert transport["motif"]["code"] == "GROUPE_NON_LU"
        assert transport["montant_convention"] is None
        assert transport["difference"] is None

    assert context["association_status"] == "caller_declared"
    assert context["backend_document_association_verified"] is False
    assert context["use_as_established_legal_fact"] is False
    assert context["unit_conversion_performed"] is False
    assert context["legal_conclusion"] is None
    assert context["salary_claim"] is None



def test_document_confirmation_mapping(
    joint_accounting_execution
):
    # Recuperer exclusivement les originaux de la revue DS1.
    data = joint_accounting_execution
    flow = data["flow"]
    args = data["args"]

    review = flow._sessions[args["review_id"]]

    original = deepcopy(review)
    response = review["raw_ds3"]
    fields = response["result"]["fields"]

    # Selection explicite du scenario de qualification.
    selected_fields = {
        "base_salary",
        "gross_salary",
        "cnss_employee",
    }

    assert selected_fields <= set(args["confirmed_fields"])

    facts = [
        fact for fact in review["facts"]
        if fact["field_name"] in selected_fields
    ]

    assert len(facts) == 3

    assert {
        fact["field_name"] for fact in facts
    } == selected_fields

    selected_ids = []

    for fact in facts:
        field = fields[fact["field_name"]]

        # Verifier les valeurs et la provenance originales.
        assert fact["user_confirmed"] is False
        assert fact["confidence"] == field["confidence"]
        assert fact["citation"]["citation_id"] == field["citation_id"]
        assert fact["document_id"] == response["document_id"]
        assert fact["subject_id"] == review["public"]["subject_id"]
        assert fact["evidence_id"] == review["evidence_id"]

        # Seuls les faits admissibles peuvent etre selectionnes.
        assert fact["fact_id"] in review["selectable"]

        selected_ids.append(fact["fact_id"])

        print(
            "CONFIRMED FIELD:", fact["field_name"],
            "FACT ID:", fact["fact_id"],
            "CITATION:", fact["citation"]["citation_id"],
        )

    assert len(set(selected_ids)) == 3

    # La correspondance ne doit confirmer aucun fait elle-meme.
    assert review == original

    print("EXPLICIT FIELD SELECTION: 3")
    print("ELIGIBLE FACT IDENTIFIERS: 3")
    print("DOCUMENTARY PROVENANCE: PRESERVED")
    print("AUTOMATIC FACT CONFIRMATION: NONE")
    print("ORIGINAL REVIEW MUTATION: NONE")

from src.orchestrator.strict_ds4_backend import (
    MemoryExecutionStore,
    TrustedDS4Backend,
)


@pytest.fixture
def joint_registered_execution(joint_accounting_execution):
    data = joint_accounting_execution

    flow = data["flow"]
    args = data["args"]
    auth = data["session"]
    handoff = deepcopy(data["handoff"])

    review = flow._sessions[args["review_id"]]
    request = review["request"]
    original_ds3 = deepcopy(review["raw_ds3"])

    context = handoff["conditional_payroll_context"]
    exchanges = handoff["ds5_exchanges"]

    case_id = request["case_id"]
    request_id = request["request_id"]
    document_id = original_ds3["document_id"]

    # Verifier la provenance originale sans modifier le handoff.
    evidence = next(
        item for item in request["evidence"]
        if item["evidence_id"] == review["evidence_id"]
    )

    assert context["source_reference"] == evidence["source"]
    assert context["source_request_id"] == request_id
    assert context["document_id"] == document_id
    assert context["subject_id"] == review["public"]["subject_id"]

    # Selection explicite des faits du scenario de test.
    selected_fields = {
        "base_salary",
        "gross_salary",
        "cnss_employee",
    }

    assert selected_fields <= set(args["confirmed_fields"])

    selected_ids = [
        fact["fact_id"]
        for fact in review["facts"]
        if fact["field_name"] in selected_fields
        and fact["fact_id"] in review["selectable"]
    ]

    assert len(selected_ids) == 3
    assert len(set(selected_ids)) == 3

    # Construire un plan serveur synthetique explicite.
    salary_ids = [
        exchange["request"]["request_id"]
        for exchange in exchanges
    ]

    plan = {
        "expected_ds3_document_ids": [document_id],
        "expected_ds5_request_ids": salary_ids,
        "correlation_manifest": {
            "correlation_version": "ds4_salary_correlation.v1",
            "case_id": case_id,
            "request_id": request_id,
            "associations": [
                {
                    "ds5_request_id": salary_id,
                    "association_mode": "document_linked",
                    "subject_id": context["subject_id"],
                    "document_ids": [document_id],
                }
                for salary_id in salary_ids
            ],
        },
        "conditional_context_required": True,
        "joint_handoff_required": True,
        "conditional_payroll_context": deepcopy(context),
    }

    indexed = {
        exchange["request"]["request_id"]: deepcopy(exchange)
        for exchange in exchanges
    }

    original_plan = deepcopy(plan)
    original_handoff = deepcopy(handoff)

    store = MemoryExecutionStore()
    loaded = []

    # Fournisseurs serveur locaux du scenario de qualification.
    def load_plan(**scope):
        assert scope["organization_id"] == auth.actor.organization_id
        assert scope["case_id"] == case_id
        assert scope["request_id"] == request_id

        return deepcopy(plan)

    def load_salary_exchange(**scope):
        assert scope["organization_id"] == auth.actor.organization_id
        assert scope["case_id"] == case_id

        identifier = scope["request_id"]
        assert identifier in indexed

        loaded.append(identifier)

        return deepcopy(indexed[identifier])

    # Utiliser la vraie interface d'enregistrement DS1 V9.
    registration = flow.register_strict_execution(
        authenticated_session=auth,
        context=args["context"],
        repository=args["repository"],
        review_id=args["review_id"],
        confirmed_fact_ids=selected_ids,
        confirm_document_link=True,
        load_plan=load_plan,
        load_salary_exchange=load_salary_exchange,
        execution_store=store,
    )

    record = store.load(
        organization_id=auth.actor.organization_id,
        case_id=case_id,
        request_id=request_id,
    )

    assert record is not None
    assert registration["status"] == "registered_for_strict_execution"

    assert record.joint_handoff_required is True
    assert record.conditional_context_required is True
    assert record.session_id == auth.session_id

    assert record.inputs["conditional_payroll_context"] == context
    assert record.inputs["ds5_exchanges"] == exchanges
    assert record.inputs["ds3_documents"][0]["response"] == original_ds3

    confirmed = record.inputs["request"]["document_facts"]

    assert {f["fact_id"] for f in confirmed} == set(selected_ids)
    assert all(f["user_confirmed"] is True for f in confirmed)

    assert sorted(loaded) == sorted(salary_ids)
    assert plan == original_plan
    assert handoff == original_handoff
    assert review["raw_ds3"] == original_ds3

    assert data["calls"] == ["ds3"]

    return {
        "registration": registration,
        "record": record,
        "store": store,
        "session": auth,
        "handoff": handoff,
    }


def test_joint_strict_registration(joint_registered_execution):
    result = joint_registered_execution
    record = result["record"]

    print("JOINT POLICY:", record.joint_handoff_required)
    print("CONFIRMED DS4 FACTS:", len(
        record.inputs["request"]["document_facts"]
    ))
    print("ORIGINAL DS5 EXCHANGES:", len(
        record.inputs["ds5_exchanges"]
    ))
    print("EVIDENCE SOURCE: ORIGINAL SESSION")
    print("DS3 ORIGINAL: PRESERVED")
    print("DS5 ORIGINALS: PRESERVED")
    print("PR89 METADATA: PRESERVED")
    print("PREMATURE DS2 EXECUTION: NONE")

def test_joint_prepared_execution(joint_registered_execution):
    data = joint_registered_execution

    registration = data["registration"]
    record = data["record"]
    store = data["store"]
    auth = data["session"]
    handoff = data["handoff"]

    original_record = deepcopy(record)
    original_handoff = deepcopy(handoff)

    retrieval_calls = []

    def forbidden_retrieval(*args, **kwargs):
        retrieval_calls.append("ds2")
        pytest.fail("PREPARED must not execute DS2")

    # Executer le vrai backend strict V9.
    backend = TrustedDS4Backend(
        case_id=registration["case_id"],
        request_id=registration["request_id"],
        authenticate=lambda: auth,
        authorize=lambda **kwargs: True,
        load_record=store.load,
        retrieval=forbidden_retrieval,
    )

    result = backend.run(live=False)

    assert result["pipeline_status"] == "preparatory"
    assert retrieval_calls == []

    context = handoff["conditional_payroll_context"]
    exchanges = handoff["ds5_exchanges"]

    # Identifier les livrables par leur contexte conditionnel.
    def collect_reports(node):
        reports = []

        if isinstance(node, dict):
            if (
                "sections" in node
                and "conditional_payroll_context" in node
            ):
                reports.append(node)

            for value in node.values():
                reports.extend(collect_reports(value))

        elif isinstance(node, list):
            for value in node:
                reports.extend(collect_reports(value))

        return reports

    reports = collect_reports(result)

    s7 = [r for r in reports if len(r["sections"]) == 5]
    s8 = [r for r in reports if len(r["sections"]) == 10]

    assert s7, "Missing S7 conditional deliverable"
    assert s8, "Missing S8 conditional report"

    # Verifier la conservation integrale du contexte PR89.
    for report in s7 + s8:
        assert report["conditional_payroll_context"] == context

    for report in s8:
        assessments = report[
            "ds5_salary_context"
        ]["salary_assessments"]

        assert len(assessments) == 2

        for exchange, assessment in zip(
            exchanges, assessments
        ):
            assert assessment["original_request"] == exchange["request"]
            assert assessment["original_response"] == exchange["response"]

    # Preserver les limites juridiques du contexte.
    assert context["requires_joint_consumption"] is True
    assert context["legal_conclusion"] is None
    assert context["salary_claim"] is None
    assert context["use_as_established_legal_fact"] is False
    assert context["unit_conversion_performed"] is False
    assert context["backend_document_association_verified"] is False

    # Verifier l idempotence et l absence de mutation.
    assert backend.run(live=False) == result
    assert retrieval_calls == []

    assert record == original_record
    assert handoff == original_handoff

    stored = store.load(
        organization_id=auth.actor.organization_id,
        case_id=registration["case_id"],
        request_id=registration["request_id"],
    )

    assert stored == original_record

    print("PIPELINE STATUS:", result["pipeline_status"])
    print("S7 CONDITIONAL CONTEXT: PRESERVED")
    print("S8 CONDITIONAL CONTEXT: PRESERVED")
    print("ORIGINAL DS5 EXCHANGES: PRESERVED")
    print("JOINT CONSUMPTION: PRESERVED")
    print("DS2 RETRIEVAL CALLS:", len(retrieval_calls))
    print("LEGAL CONCLUSION: NONE")
    print("SALARY CLAIM: NONE")
    print("CACHE IDEMPOTENCE: VALID")
    print("SERVER SNAPSHOT MUTATION: NONE")

def test_joint_live_execution(joint_registered_execution):
    from src.legal_retrieval.contract.handler import (
        handle as ds2_handle,
    )

    data = joint_registered_execution

    registration = data["registration"]
    record = data["record"]
    store = data["store"]
    auth = data["session"]
    handoff = data["handoff"]

    original_record = deepcopy(record)
    original_handoff = deepcopy(handoff)

    retrieval_calls = []
    retrieval_responses = []

    # Executer le veritable moteur de recherche DS2.
    def retrieval(request, *, live):
        assert live is True

        assert request == record.inputs["ds2_request"]

        retrieval_calls.append(deepcopy(request))

        response = ds2_handle(request, live=True)

        retrieval_responses.append(deepcopy(response))

        assert response["status"] == "ok"
        assert response["mode"] == "live"

        return response

    backend = TrustedDS4Backend(
        case_id=registration["case_id"],
        request_id=registration["request_id"],
        authenticate=lambda: auth,
        authorize=lambda **kwargs: True,
        load_record=store.load,
        retrieval=retrieval,
    )

    result = backend.run(live=True)

    assert result["pipeline_status"] == "preparatory"
    assert len(retrieval_calls) == 1
    assert len(retrieval_responses) == 1

    context = handoff["conditional_payroll_context"]
    exchanges = handoff["ds5_exchanges"]

    # Identifier les rapports conditionnels S7/S8.
    def collect_reports(node):
        reports = []

        if isinstance(node, dict):
            if (
                "sections" in node
                and "conditional_payroll_context" in node
            ):
                reports.append(node)

            for value in node.values():
                reports.extend(collect_reports(value))

        elif isinstance(node, list):
            for value in node:
                reports.extend(collect_reports(value))

        return reports

    reports = collect_reports(result)

    s7 = [r for r in reports if len(r["sections"]) == 5]
    s8 = [r for r in reports if len(r["sections"]) == 10]

    assert s7
    assert s8

    # Preserver toutes les metadonnees originales PR89.
    for report in s7 + s8:
        assert report["conditional_payroll_context"] == context

    for report in s8:
        assessments = report[
            "ds5_salary_context"
        ]["salary_assessments"]

        assert len(assessments) == len(exchanges)

        for exchange, assessment in zip(exchanges, assessments):
            assert assessment["original_request"] == exchange["request"]
            assert assessment["original_response"] == exchange["response"]

    # Conserver les limites juridiques.
    assert context["requires_joint_consumption"] is True
    assert context["legal_conclusion"] is None
    assert context["salary_claim"] is None
    assert context["use_as_established_legal_fact"] is False
    assert context["backend_document_association_verified"] is False
    assert context["unit_conversion_performed"] is False

    # Verifier que le cache ne relance pas DS2.
    assert backend.run(live=True) == result
    assert len(retrieval_calls) == 1

    stored = store.load(
        organization_id=auth.actor.organization_id,
        case_id=registration["case_id"],
        request_id=registration["request_id"],
    )

    assert stored == original_record
    assert record == original_record
    assert handoff == original_handoff

    print("PIPELINE STATUS:", result["pipeline_status"])
    # Qualifier la tracabilite des sources juridiques reelles.
    from src.track_a_legal.tools.ds2_v1_legal_sources import (
        map_ds2_to_v1_legal_sources,
    )

    mapped_sources = map_ds2_to_v1_legal_sources(
        deepcopy(retrieval_responses[0])
    )

    assert mapped_sources

    source_index = {
        item["source_id"]: item
        for item in mapped_sources
    }

    assert len(source_index) == len(mapped_sources)


    # Verify the actual BIS article returned by LIVE DS2.
    bis_id = "CCS-CONSTRUCTION-METALLIQUE-ART-53BIS-v1"

    assert bis_id in source_index

    bis_source = source_index[bis_id]

    assert bis_source["reference"] == (
        "CCS-CONSTRUCTION-METALLIQUE - Article 53 bis"
    )

    original_bis = next(
        item for item in retrieval_responses[0]["results"]
        if item["article_id"] == bis_id
    )

    # Original DS2 metadata must remain unchanged.
    assert original_bis["article_number"] == 53
    assert bis_source["article_id"] == original_bis["article_id"]
    assert bis_source["text"] == original_bis["text"]

    assert bis_source["effective_from"] == original_bis["effective_from"]
    assert bis_source["effective_to"] == original_bis["effective_to"]

    # Ordinary references must remain unchanged.
    assert source_index["CC-CADRE-ART-2-v1"]["reference"] == (
        "CC-CADRE - Article 2"
    )

    print("ARTICLE 53BIS REFERENCE: PRESERVED")
    print("ORIGINAL ARTICLE NUMBER: PRESERVED")
    print("ORDINARY ARTICLE REFERENCE: PRESERVED")

    expected_ids = set(source_index)

    analysis = result["analysis"]

    collections = {
        "SOURCE ASSESSMENTS":
            analysis["legal_source_assessments"],
        "TEMPORAL ASSESSMENTS":
            analysis["legal_temporal_assessments"],
        "TEMPORAL FINDINGS":
            analysis["temporal_consistency_findings"],
        "FIVE PILLARS":
            analysis["five_pillars"]["pillars"]["regles"],
        "S7 LEGAL SOURCES":
            result["deliverable_s7"]["sections"][2]["content"],
        "S8 LEGAL SOURCES":
            result["report_s8"]["sections"][7]["content"],
        "S8 TEMPORAL FINDINGS":
            result["report_s8"]["sections"][8]["content"][
                "temporal_consistency_findings"
            ],
    }

    # Exiger la couverture exacte des sources du scenario.
    for label, items in collections.items():
        ids = [item["source_id"] for item in items]

        assert len(ids) == len(set(ids)), label
        assert set(ids) == expected_ids, label

        print(label, ":", len(ids), "/", len(expected_ids))

    # Controler les metadonnees effectivement exposees.
    for label in ("S7 LEGAL SOURCES", "S8 LEGAL SOURCES"):
        for item in collections[label]:
            original = source_index[item["source_id"]]

            for key in (
                "article_id",
                "reference",
                "citation",
                "effective_from",
                "effective_to",
                "validity_status",
                "version",
                "version_group",
                "applicable_at_reference_date",
            ):
                if key in item and key in original:
                    assert item[key] == original[key], (
                        label, item["source_id"], key
                    )

            print(
                label,
                item["source_id"],
                "EXPOSED KEYS:",
                sorted(item),
            )

    # P0.4: require complete original DS2 provenance.
    original_response = retrieval_responses[0]

    raw_index = {
        article["article_id"]: article
        for article in original_response["results"]
    }

    for label in ("S7 LEGAL SOURCES", "S8 LEGAL SOURCES"):
        for item in collections[label]:
            identifier = item["source_id"]
            normalized = source_index[identifier]
            original = raw_index[identifier]

            # Tous les champs normalises sont maintenant obligatoires.
            for key, value in normalized.items():
                assert key in item, (label, identifier, key)
                assert item[key] == value

            assert item["original_ds2_article"] == original
            assert item["original_ds2_citation"] == original["citation"]
            assert item["citation_origin"] == "original_ds2_response"
            assert item["official_authenticity_confirmed"] is False
            assert item["lawyer_validated"] is False

    # Verifier la coherence et l'isolation des deux livrables.
    s7_index = {
        item["source_id"]: item
        for item in collections["S7 LEGAL SOURCES"]
    }

    s8_index = {
        item["source_id"]: item
        for item in collections["S8 LEGAL SOURCES"]
    }

    for identifier in expected_ids:
        left = s7_index[identifier]
        right = s8_index[identifier]

        assert left == right
        assert left is not right
        assert left["original_ds2_citation"] is not (
            right["original_ds2_citation"]
        )

    print("ORIGINAL DS2 ARTICLES S7/S8: PRESERVED")
    print("ORIGINAL DS2 CITATIONS S7/S8: PRESERVED")
    print("NORMALIZED DS4 REFERENCES: PRESERVED")
    print("LEGAL SOURCE PROJECTION ISOLATION: VALID")

    # Signaler les ecarts de libelle sans modifier DS2.
    for item in mapped_sources:
        if (
            "53BIS" in item["article_id"]
            and item["reference"].endswith("Article 53")
        ):
            print(
                "REFERENCE LABEL REVIEW REQUIRED:",
                item["article_id"],
                item["reference"],
            )

    # Maintenir le statut preparatoire des livrables.
    for report in (
        result["deliverable_s7"],
        result["report_s8"],
    ):
        assert report["lawyer_validated"] is False
        assert report["legal_conclusion"] is None

    print("LEGAL SOURCE COVERAGE S7 S8: VALIDATED")
    print("UNKNOWN LEGAL SOURCE IDENTIFIERS: NONE")
    print("LAWYER VALIDATION: FALSE")

    print("REAL DS2 STATUS:", retrieval_responses[0]["status"])
    print("REAL DS2 MODE:", retrieval_responses[0]["mode"])
    print("REAL DS2 CALLS:", len(retrieval_calls))
    print("PR89 JOINT CONTEXT: PRESERVED")
    print("S7 S8 METADATA: PRESERVED")
    print("ORIGINAL DS5 EXCHANGES: PRESERVED")
    print("LEGAL CONCLUSION: NONE")
    print("SALARY CLAIM: NONE")
    print("LIVE CACHE IDEMPOTENCE: VALID")
    print("SERVER SNAPSHOT MUTATION: NONE")

@pytest.mark.parametrize("selected_fields,accepted", [
    ({"base_salary"}, True),
    ({"gross_salary"}, False),
    ({"gross_salary", "cnss_employee"}, False),
])
def test_joint_base_confirmation_required(
    joint_accounting_execution,
    selected_fields,
    accepted,
):
    from src.orchestrator.strict_ds4_backend import BackendTrustError

    data = joint_accounting_execution
    flow = data["flow"]
    args = data["args"]
    auth = data["session"]

    handoff = deepcopy(data["handoff"])
    context = handoff["conditional_payroll_context"]
    exchanges = handoff["ds5_exchanges"]

    review = flow._sessions[args["review_id"]]
    request = review["request"]

    original_review = deepcopy(review)
    original_handoff = deepcopy(handoff)
    original_calls = deepcopy(data["calls"])

    case_id = request["case_id"]
    request_id = request["request_id"]
    document_id = context["document_id"]

    # Selection explicite des faits a confirmer.
    selected_ids = [
        fact["fact_id"]
        for fact in review["facts"]
        if fact["field_name"] in selected_fields
        and fact["fact_id"] in review["selectable"]
    ]

    assert len(selected_ids) == len(selected_fields)

    indexed = {
        exchange["request"]["request_id"]: exchange
        for exchange in exchanges
    }

    plan = {
        "expected_ds3_document_ids": [document_id],
        "expected_ds5_request_ids": list(indexed),
        "correlation_manifest": {
            "correlation_version": "ds4_salary_correlation.v1",
            "case_id": case_id,
            "request_id": request_id,
            "associations": [
                {
                    "ds5_request_id": identifier,
                    "association_mode": "document_linked",
                    "subject_id": context["subject_id"],
                    "document_ids": [document_id],
                }
                for identifier in indexed
            ],
        },
        "conditional_context_required": True,
        "joint_handoff_required": True,
        "conditional_payroll_context": deepcopy(context),
    }

    store = MemoryExecutionStore()

    def register():
        return flow.register_strict_execution(
            authenticated_session=auth,
            context=args["context"],
            repository=args["repository"],
            review_id=args["review_id"],
            confirmed_fact_ids=selected_ids,
            confirm_document_link=True,
            load_plan=lambda **scope: deepcopy(plan),
            load_salary_exchange=lambda **scope: deepcopy(
                indexed[scope["request_id"]]
            ),
            execution_store=store,
        )

    def stored_record():
        return store.load(
            organization_id=auth.actor.organization_id,
            case_id=case_id,
            request_id=request_id,
        )

    if accepted:
        registration = register()

        assert registration["status"] == (
            "registered_for_strict_execution"
        )

        record = stored_record()
        assert record is not None

        confirmed = record.inputs["request"]["document_facts"]

        assert len(confirmed) == 1
        assert confirmed[0]["field_name"] == "base_salary"
        assert confirmed[0]["user_confirmed"] is True

        print("EXPLICIT BASE SALARY: ACCEPTED")

    else:
        with pytest.raises(
            BackendTrustError,
            match="Explicit confirmed base salary fact required",
        ):
            register()

        # Aucun snapshot ne doit etre cree apres un refus.
        with pytest.raises(
            BackendTrustError,
            match="Execution not registered",
        ):
            stored_record()

        print("MISSING BASE CONFIRMATION: REJECTED")
        print("UNAUTHORIZED SNAPSHOT: NONE")

    assert review == original_review
    assert handoff == original_handoff
    assert data["calls"] == original_calls

    print("SELECTED FIELDS:", sorted(selected_fields))
    print("ORIGINAL SOURCES: PRESERVED")
    print("AUTOMATIC CONFIRMATION: NONE")

@pytest.mark.parametrize("mutation", [
    "salary_amount",
    "fact_amount",
    "fact_citation",
])
def test_joint_base_provenance_tampering(
    joint_accounting_execution, mutation
):
    from src.orchestrator.strict_ds4_backend import BackendTrustError

    data = joint_accounting_execution
    flow = data["flow"]
    args = data["args"]
    auth = data["session"]

    handoff = deepcopy(data["handoff"])
    context = handoff["conditional_payroll_context"]
    exchanges = handoff["ds5_exchanges"]

    review = flow._sessions[args["review_id"]]
    request = review["request"]

    case_id = request["case_id"]
    request_id = request["request_id"]
    document_id = context["document_id"]

    fact = next(
        item for item in review["facts"]
        if item["field_name"] == "base_salary"
    )

    assert fact["fact_id"] in review["selectable"]

    original_ds3 = deepcopy(review["raw_ds3"])
    original_calls = deepcopy(data["calls"])

    # Simuler une falsification ciblee dans les donnees de test.
    if mutation == "salary_amount":
        salary_request = exchanges[0]["request"]

        assert salary_request["params"][
            "salaire_base_imprime"
        ] == "500.000"

        salary_request["params"][
            "salaire_base_imprime"
        ] = "501.000"

        # Recalculer avec le vrai moteur DS5 afin de conserver
        # un echange comptable structurellement coherent.
        response = accounting(deepcopy(salary_request))
        assert response["status"] == "ok"
        exchanges[0]["response"] = response

    elif mutation == "fact_amount":
        fact["value"] = "501.000"

    elif mutation == "fact_citation":
        fact["citation"]["citation_id"] = "p1_l11"

    indexed = {
        exchange["request"]["request_id"]: exchange
        for exchange in exchanges
    }

    plan = {
        "expected_ds3_document_ids": [document_id],
        "expected_ds5_request_ids": list(indexed),
        "correlation_manifest": {
            "correlation_version": "ds4_salary_correlation.v1",
            "case_id": case_id,
            "request_id": request_id,
            "associations": [
                {
                    "ds5_request_id": identifier,
                    "association_mode": "document_linked",
                    "subject_id": context["subject_id"],
                    "document_ids": [document_id],
                }
                for identifier in indexed
            ],
        },
        "conditional_context_required": True,
        "joint_handoff_required": True,
        "conditional_payroll_context": deepcopy(context),
    }

    store = MemoryExecutionStore()

    before_review = deepcopy(review)
    before_handoff = deepcopy(handoff)

    # Le serveur doit refuser avant toute sauvegarde.
    with pytest.raises(
        BackendTrustError,
        match="Confirmed base salary provenance mismatch",
    ):
        flow.register_strict_execution(
            authenticated_session=auth,
            context=args["context"],
            repository=args["repository"],
            review_id=args["review_id"],
            confirmed_fact_ids=[fact["fact_id"]],
            confirm_document_link=True,
            load_plan=lambda **scope: deepcopy(plan),
            load_salary_exchange=lambda **scope: deepcopy(
                indexed[scope["request_id"]]
            ),
            execution_store=store,
        )

    # Verifier l'absence de snapshot apres le refus.
    with pytest.raises(
        BackendTrustError,
        match="Execution not registered",
    ):
        store.load(
            organization_id=auth.actor.organization_id,
            case_id=case_id,
            request_id=request_id,
        )

    assert review == before_review
    assert handoff == before_handoff
    assert review["raw_ds3"] == original_ds3
    assert data["calls"] == original_calls

    print("TAMPERING REJECTED:", mutation)
    print("UNAUTHORIZED SNAPSHOT: NONE")
    print("ORIGINAL DS3 RESPONSE: PRESERVED")


@pytest.mark.parametrize("mutation", [
    "categorie",
    "degre",
    "regime_heures",
    "mode_paie",
    "date",
    "anciennete_annees",
    "primes_imprimees",
    "missing_preparation",
])
def test_p03_authenticated_payroll_binding(
    joint_accounting_execution, mutation
):
    """P0.3: reject changes after authenticated preparation."""
    from datetime import date, timedelta
    from decimal import Decimal
    from src.orchestrator.strict_ds4_backend import BackendTrustError

    data = joint_accounting_execution
    flow, args, auth = data["flow"], data["args"], data["session"]
    review = flow._sessions[args["review_id"]]
    request = review["request"]

    handoff = deepcopy(data["handoff"])
    context = handoff["conditional_payroll_context"]
    exchanges = handoff["ds5_exchanges"]

    selected_ids = [
        fact["fact_id"] for fact in review["facts"]
        if fact["field_name"] == "base_salary"
        and fact["fact_id"] in review["selectable"]
    ]

    assert len(selected_ids) == 1

    # Modifier seulement les donnees synthetiques du test.
    if mutation == "missing_preparation":
        review.pop("strict_payroll_preparation")
        expected_error = "Authenticated payroll preparation required"
    else:
        expected_error = "Authenticated payroll parameters mismatch"

        for exchange in exchanges:
            salary_request = exchange["request"]
            params = salary_request["params"]

            assert params.get(mutation) is not None

            if mutation in ("categorie", "degre"):
                old = params[mutation]
                params[mutation] = type(old)(int(old) + 1)

            elif mutation == "regime_heures":
                params[mutation] = (
                    48 if params[mutation] == 40 else 40
                )

            elif mutation == "mode_paie":
                params[mutation] = (
                    "mensuel" if params[mutation] == "horaire"
                    else "horaire"
                )

            elif mutation == "date":
                params[mutation] = (
                    date.fromisoformat(params[mutation])
                    + timedelta(days=1)
                ).isoformat()

            elif mutation == "anciennete_annees":
                params[mutation] += 1

            elif mutation == "primes_imprimees":
                prime = params[mutation][0]
                prime["montant"] = format(
                    Decimal(prime["montant"]) + Decimal("1"),
                    ".3f"
                )

            # Recalcul DS5 pour maintenir un echange valide.
            exchange["response"] = accounting(
                deepcopy(salary_request)
            )
            assert exchange["response"]["status"] == "ok"

    indexed = {
        exchange["request"]["request_id"]: exchange
        for exchange in exchanges
    }

    plan = {
        "expected_ds3_document_ids": [context["document_id"]],
        "expected_ds5_request_ids": list(indexed),
        "correlation_manifest": {
            "correlation_version": "ds4_salary_correlation.v1",
            "case_id": request["case_id"],
            "request_id": request["request_id"],
            "associations": [
                {
                    "ds5_request_id": identifier,
                    "association_mode": "document_linked",
                    "subject_id": context["subject_id"],
                    "document_ids": [context["document_id"]],
                }
                for identifier in indexed
            ],
        },
        "conditional_context_required": True,
        "joint_handoff_required": True,
        "conditional_payroll_context": context,
    }

    store = MemoryExecutionStore()
    original_review = deepcopy(review)
    original_handoff = deepcopy(data["handoff"])
    original_calls = deepcopy(data["calls"])

    # Le refus doit intervenir avant toute sauvegarde.
    with pytest.raises(BackendTrustError, match=expected_error):
        flow.register_strict_execution(
            authenticated_session=auth,
            context=args["context"],
            repository=args["repository"],
            review_id=args["review_id"],
            confirmed_fact_ids=selected_ids,
            confirm_document_link=True,
            load_plan=lambda **scope: deepcopy(plan),
            load_salary_exchange=lambda **scope: deepcopy(
                indexed[scope["request_id"]]
            ),
            execution_store=store,
        )

    # Aucun snapshot non autorise ne doit exister.
    with pytest.raises(
        BackendTrustError, match="Execution not registered"
    ):
        store.load(
            organization_id=auth.actor.organization_id,
            case_id=request["case_id"],
            request_id=request["request_id"],
        )

    assert review == original_review
    assert data["handoff"] == original_handoff
    assert data["calls"] == original_calls

    print("P0.3 REJECTED:", mutation)
    print("UNAUTHORIZED SNAPSHOT: NONE")
    print("ORIGINAL SOURCES: PRESERVED")


def test_p03_preparation_copy_isolation(joint_accounting_execution):
    """La preparation retournee ne peut pas modifier la copie serveur."""
    data = joint_accounting_execution
    flow, args, auth = data["flow"], data["args"], data["session"]

    prepared = flow.prepare_payroll_comparisons(
        **args, authenticated_session=auth
    )

    review = flow._sessions[args["review_id"]]
    binding = review["strict_payroll_preparation"]
    original = deepcopy(binding)

    assert binding["prepared"] == prepared

    prepared["comparisons"][0]["request"]["params"][
        "salaire_base_imprime"
    ] = "9999.000"

    prepared["confirmed_document_fields"].clear()
    prepared["document_citations"].clear()

    assert binding == original
    assert binding["prepared"] != prepared

    print("PREPARATION COPY ISOLATION: VALID")


def test_p03_previous_preparation_rejected(joint_accounting_execution):
    """Une nouvelle preparation invalide les anciennes requetes."""
    from src.orchestrator.strict_ds4_backend import BackendTrustError

    data = joint_accounting_execution
    flow, args, auth = data["flow"], data["args"], data["session"]

    review = flow._sessions[args["review_id"]]
    request = review["request"]

    handoff = deepcopy(data["handoff"])
    context = handoff["conditional_payroll_context"]
    exchanges = handoff["ds5_exchanges"]

    previous = deepcopy(review["strict_payroll_preparation"])

    # Effectuer une nouvelle preparation authentifiee.
    flow.prepare_payroll_comparisons(
        **args, authenticated_session=auth
    )

    current = review["strict_payroll_preparation"]

    assert previous != current

    old_ids = {
        c["request"]["request_id"]
        for c in previous["prepared"]["comparisons"]
    }

    new_ids = {
        c["request"]["request_id"]
        for c in current["prepared"]["comparisons"]
    }

    assert old_ids.isdisjoint(new_ids)

    selected_ids = [
        fact["fact_id"] for fact in review["facts"]
        if fact["field_name"] == "base_salary"
        and fact["fact_id"] in review["selectable"]
    ]

    indexed = {
        e["request"]["request_id"]: e for e in exchanges
    }

    plan = {
        "expected_ds3_document_ids": [context["document_id"]],
        "expected_ds5_request_ids": list(indexed),
        "correlation_manifest": {
            "correlation_version": "ds4_salary_correlation.v1",
            "case_id": request["case_id"],
            "request_id": request["request_id"],
            "associations": [
                {
                    "ds5_request_id": identifier,
                    "association_mode": "document_linked",
                    "subject_id": context["subject_id"],
                    "document_ids": [context["document_id"]],
                }
                for identifier in indexed
            ],
        },
        "conditional_context_required": True,
        "joint_handoff_required": True,
        "conditional_payroll_context": context,
    }

    store = MemoryExecutionStore()

    # Refuser les anciens echanges avant toute sauvegarde.
    with pytest.raises(
        BackendTrustError,
        match="Authenticated payroll parameters mismatch"
    ):
        flow.register_strict_execution(
            authenticated_session=auth,
            context=args["context"],
            repository=args["repository"],
            review_id=args["review_id"],
            confirmed_fact_ids=selected_ids,
            confirm_document_link=True,
            load_plan=lambda **scope: deepcopy(plan),
            load_salary_exchange=lambda **scope: deepcopy(
                indexed[scope["request_id"]]
            ),
            execution_store=store,
        )

    with pytest.raises(
        BackendTrustError, match="Execution not registered"
    ):
        store.load(
            organization_id=auth.actor.organization_id,
            case_id=request["case_id"],
            request_id=request["request_id"],
        )

    assert review["strict_payroll_preparation"] == current

    print("PREVIOUS PREPARATION: REJECTED")
    print("LATEST PREPARATION: PRESERVED")
    print("UNAUTHORIZED SNAPSHOT: NONE")
