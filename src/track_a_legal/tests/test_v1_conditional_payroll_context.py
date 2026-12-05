import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.track_a_legal.v1_conditional_payroll_context import (
    validate_conditional_payroll_context,
)


@pytest.fixture
def bundle():
    # Charger une nouvelle copie des donnees synthetiques.
    path = (
        Path(__file__).parent
        / "fixtures"
        / "ds1_conditional_handoff_v0.json"
    )
    return json.loads(path.read_text(encoding="utf-8"))


def validate(bundle):
    # Utiliser un identifiant attendu independant du contexte.
    return validate_conditional_payroll_context(
        case_id="case-ds4-conditional-payroll",
        exchanges=bundle["ds5_exchanges"],
        context=bundle["conditional_payroll_context"],
    )


def test_original_handoff(bundle):
    # Verifier la conservation du contexte complet.
    before = deepcopy(bundle)
    result = validate(bundle)

    assert result == bundle["conditional_payroll_context"]
    assert len(result["scenarios"]) == 2
    assert len(result["documentary_provenance"]) == 10
    assert bundle == before


def test_deep_copy_isolation(bundle):
    # Toute modification du resultat doit rester isolee.
    before = deepcopy(bundle)
    result = validate(bundle)
    result["scenarios"][0]["parameter_states"]["secteur"]["value"] = "changed"
    assert bundle == before


def test_independent_professional_hypotheses(bundle):
    # Ne jamais selectionner automatiquement une population.
    result = validate(bundle)

    assert {
        s["parameter_states"]["population"]["value"]
        for s in result["scenarios"]
    } == {"admin_tech", "execution"}

    assert result["legal_conclusion"] is None
    assert result["salary_claim"] is None


@pytest.mark.parametrize("field,value", [
    ("case_id", "foreign"),
    ("association_status", "authenticated"),
    ("evaluation_status", "verified"),
    ("backend_document_association_verified", True),
    ("legal_conclusion", "approved"),
    ("salary_claim", "44.533"),
    ("use_as_established_legal_fact", True),
    ("unit_conversion_performed", True),
    ("source_bundle_version", "unknown"),
    ("case_reference_date", "2026-02-30"),
])
def test_unsafe_context_rejected(bundle, field, value):
    # Refuser les declarations incompatibles avec le contrat.
    bundle["conditional_payroll_context"][field] = value
    with pytest.raises(ValueError):
        validate(bundle)


@pytest.mark.parametrize("mutation", [
    lambda c, e: e[0].update(case_id="foreign"),
    lambda c, e: e.pop(),
    lambda c, e: e.append(deepcopy(e[0])),
    lambda c, e: c["scenarios"].pop(),
    lambda c, e: c["scenarios"][1].update(
        scenario_id=c["scenarios"][0]["scenario_id"]),
    lambda c, e: c["scenarios"][0].update(request_id="unknown"),
    lambda c, e: c["scenarios"][1].update(
        request_id=c["scenarios"][0]["request_id"]),
    lambda c, e: c["scenarios"][0]["parameter_states"]["secteur"].update(
        status="authenticated"),
    lambda c, e: c["scenarios"][0]["parameter_states"]["population"].update(
        value="execution"),
    lambda c, e: c["scenarios"][0]["parameter_states"]["secteur"].update(
        value="foreign"),
    lambda c, e: c["scenarios"][0]["parameter_states"]["secteur"].update(
        origin="carte"),
    lambda c, e: c["scenarios"][0]["parameter_states"]["groupe_transport"].update(
        value="cadres"),
    lambda c, e: c["scenarios"][0]["parameter_states"]["secteur"].update(
        reference=""),
    lambda c, e: e[0]["request"]["params"]["primes_imprimees"][0].update(
        groupe="cadres"),
    lambda c, e: c["scenarios"][0]["report_reservations"].pop(),
    lambda c, e: c["scenarios"][0]["report_reservations"].append(
        deepcopy(c["scenarios"][0]["report_reservations"][0])),
    lambda c, e: c["documentary_provenance"][0].update(
        document_id="foreign"),
    lambda c, e: c["documentary_provenance"].append(
        deepcopy(c["documentary_provenance"][0])),
    lambda c, e: c["documentary_provenance"][0].update(page=0),
])
def test_inconsistent_handoff_rejected(bundle, mutation):
    # Refuser les incoherences et conserver les entrees.
    mutation(
        bundle["conditional_payroll_context"],
        bundle["ds5_exchanges"],
    )

    before = deepcopy(bundle)

    with pytest.raises(ValueError):
        validate(bundle)

    assert bundle == before


@pytest.mark.parametrize("index,field", [
    (0, "message_fr"),
    (0, "message_ar"),
    (0, "reference"),
    (1, "message_fr"),
])
def test_modified_reservation_rejected(bundle, index, field):
    # Un code valide ne suffit pas si son contenu est altere.
    scenario = bundle["conditional_payroll_context"]["scenarios"][0]
    scenario["report_reservations"][index][field] = "Modified"

    with pytest.raises(ValueError, match="Modified payroll reservation"):
        validate(bundle)


@pytest.mark.parametrize("value", [6.5, -1, True, 6.49589])
def test_unverified_seniority_rejected(bundle, value):
    # Refuser une anciennete incoherente ou sans origine concordante.
    states = bundle["conditional_payroll_context"]["scenarios"][0][
        "parameter_states"
    ]

    states["anciennete_annees"] = {
        "value": value,
        "status": "hypothesis",
        "origin": "utilisateur",
        "reference": "Synthetic declaration",
    }

    with pytest.raises(ValueError):
        validate(bundle)
