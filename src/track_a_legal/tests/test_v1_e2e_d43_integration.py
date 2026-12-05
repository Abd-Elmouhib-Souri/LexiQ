"""Permanent D43 integration qualification."""

from copy import deepcopy

import pytest

from src.orchestrator import web_app as web

from src.orchestrator.tests.test_document_conformity import (
    document_review,
)

from src.orchestrator.document_conformity import (
    build_report_params,
    prime_choices,
)

from src.track_b_accounting.contract.handler import handle


@pytest.fixture
def d43_documentary_exchanges(document_review):
    # Capturer la reponse DS3 sans modifier ses valeurs.
    captured = []

    def capture(response):
        captured.append(deepcopy(response))

    review_id = document_review(
        case="DS3-01",
        transform=capture,
    )

    assert len(captured) == 1

    ds3_response = captured[0]

    review = web._DOCUMENT_REVIEWS[review_id]
    original_review = deepcopy(review)

    assert review["source_verified"] is True

    hours = review["fields"]["work_hours_regime"]

    assert str(hours["value"]) == "42"
    assert hours["confidence"] >= 0.90
    assert hours["citation_id"]
    assert "work_hours_regime" in review["confirmed_fields"]

    # Les classifications restent des selections de test.
    # Les montants proviennent exclusivement du document.
    choices = prime_choices(review)

    assert len(choices) == 2
    assert all(choice["selectable"] for choice in choices)

    codes = {
        "56.000": "prime_transport",
        "36.000": "prime_presence",
    }

    selections = [
        {
            "index": index,
            "code": codes[str(choice["amount"])],
        }
        for index, choice in enumerate(choices)
    ]

    assert len({item["code"] for item in selections}) == 2

    # Secteur configure dans la carte synthetique de test.
    card = {
        "track_b_defaults": {
            "secteur": "METALLURGIE_BATIMENT"
        }
    }

    exchanges = []

    for population in ("admin_tech", "execution"):

        # Utiliser le constructeur officiel DS1.
        params = build_report_params(
            review,
            card,
            {
                "population": population,
                "primes": deepcopy(selections),
            },
            ["fiche_de_paie"],
        )

        assert params["regime_heures"] == 42
        assert params["salaire_base_imprime"] == "641.013"
        assert params["anciennete_annees"] == 6.49589

        assert params["origines"] == {
            "secteur": "carte",
            "population": "utilisateur",
        }

        request = {
            "contract_version": "track_b.v1",
            "request_id": f"d43-e2e-{population}",
            "operation": "rapport_conformite",
            "lang": "fr",
            "params": params,
        }

        original_request = deepcopy(request)

        # Executer le moteur reel DS5.
        response = handle(request)

        assert response["status"] == "ok", response
        assert request == original_request

        exchanges.append({
            "request": deepcopy(request),
            "response": deepcopy(response),
        })

    assert review == original_review

    return {
        "ds3_response": ds3_response,
        "review": deepcopy(review),
        "exchanges": exchanges,
    }


def test_d43_documentary_exchanges(d43_documentary_exchanges):
    # Qualifier les donnees avant leur raccordement a DS4.
    data = d43_documentary_exchanges
    before = deepcopy(data)

    fields = data["ds3_response"]["result"]["fields"]

    assert str(fields["work_hours_regime"]["value"]) == "42"
    assert fields["base_salary"]["value"] == "641.013"

    assert len(data["exchanges"]) == 2

    for exchange in data["exchanges"]:

        params = exchange["request"]["params"]
        response = exchange["response"]
        rapport = response["rapport"]

        assert rapport["origines"] == params["origines"]
        assert rapport["fiche"]["regime_heures"] == 42

        smig = next(
            line for line in rapport["lignes"]
            if line["rubrique"] == "smig"
        )

        assert smig["statut"] == "non_verifiable"
        assert smig["montant_convention"] is None
        assert smig["difference"] is None

        transport = next(
            line for line in rapport["lignes"]
            if line["code"] == "prime_transport"
        )

        assert transport["statut"] == "non_verifiable"
        assert transport["motif"]["code"] == "GROUPE_NON_LU"

        base = next(
            line for line in rapport["lignes"]
            if line["rubrique"] == "salaire_base"
        )

        assert base["montant_imprime"] == "641.013"

        if params["population"] == "admin_tech":
            assert base["statut"] == "conforme"
        else:
            assert base["statut"] == "non_verifiable"
            assert base["motif"]["code"] == "UNITE_DIFFERENTE"

    assert data == before

    print("ORIGINAL DS3 RESPONSE: CAPTURED")
    print("DS1 DOCUMENTARY MAPPER: EXECUTED")
    print("ACTUAL DS5 EXCHANGES: 2")
    print("DOCUMENTARY ORIGINS: PRESERVED")
    print("SMIG 42H: NO REFERENCE AMOUNT")
    print("ORIGINAL INPUT MUTATION: NONE")



from src.track_a_legal.tests.test_v1_ds3_legal_context import (
    convert_ds3_facts_to_v1,
    assess_document_fact,
)


@pytest.fixture
def d43_documentary_facts(d43_documentary_exchanges):
    # Conserver la reponse originale DS3 et ses identifiants.
    data = deepcopy(d43_documentary_exchanges)
    response = data["ds3_response"]

    before = deepcopy(response)

    document_id = response["document_id"]

    subject_id = "P-D43-EMPLOYEE"
    evidence_id = "EV-D43-PAYSLIP"

    # Declarer explicitement la preuve du scenario de test.
    evidence = [{
        "evidence_id": evidence_id,
        "type": "document",
        "description": "Fiche de paie fictive DS3-01",
        "source": "Fixture documentaire D43",
    }]

    links = {
        document_id: evidence_id,
    }

    # Executer le convertisseur officiel DS4.
    facts = convert_ds3_facts_to_v1(
        response,
        subject_id,
        evidence,
        links,
    )

    assert facts
    assert response == before

    return {
        "data": data,
        "evidence": evidence,
        "document_links": links,
        "subject_id": subject_id,
        "facts": facts,
    }


def test_d43_original_documentary_facts(d43_documentary_facts):
    # Verifier la preservation des faits et citations originales.
    context = d43_documentary_facts
    before = deepcopy(context)

    response = context["data"]["ds3_response"]
    fields = response["result"]["fields"]

    citations = {
        item["citation_id"]: item
        for item in response["citations"]
    }

    facts = context["facts"]

    assert len({fact["fact_id"] for fact in facts}) == len(facts)

    for fact in facts:
        original = fields[fact["field_name"]]

        assert fact["document_id"] == response["document_id"]
        assert fact["subject_id"] == context["subject_id"]
        assert fact["confidence"] == original["confidence"]
        assert fact["user_confirmed"] is False

        citation = fact["citation"]

        assert citation is not None

        source = citations[citation["citation_id"]]

        assert citation["document_id"] == source["document_id"]
        assert citation["page"] == source["page"]
        assert citation["exact_excerpt"] == source["excerpt"]

        assessment = assess_document_fact(fact)

        assert assessment["eligible_for_established_fact"] is False

        print(
            "DOCUMENTARY FACT:",
            fact["field_name"],
            fact["value"],
            "CITATION:",
            citation["citation_id"],
        )

    # Le salaire de base doit rester exactement documente.
    salary = next(
        fact for fact in facts
        if fact["field_name"] == "base_salary"
    )

    assert str(salary["value"]) == "641.013"

    # Les heures restent dans le document original.
    # Le convertisseur Track A v1 ne traite que les faits monetaires.
    assert str(fields["work_hours_regime"]["value"]) == "42"

    assert not any(
        fact["field_name"] == "work_hours_regime"
        for fact in facts
    )

    assert context == before

    # Ne pas inventer un identifiant absent de la reponse DS3.
    print("DS3 ORIGINAL RESPONSE KEYS:", sorted(response))
    print("DS3 ORIGINAL CASE ID:", response.get("case_id"))
    print("DS3 ORIGINAL CARD ID:", response.get("card_id"))
    print("DS3 ORIGINAL REQUEST ID:", response["request_id"])
    print("DS3 ORIGINAL DOCUMENT ID:", response["document_id"])
    print("DOCUMENTARY FACT COUNT:", len(facts))
    print("ORIGINAL DOCUMENTARY CITATIONS: PRESERVED")
    print("DOCUMENTARY HOURS: PRESERVED IN SOURCE")
    print("AUTOMATIC FACT CONFIRMATION: NONE")
    print("ORIGINAL INPUT MUTATION: NONE")
