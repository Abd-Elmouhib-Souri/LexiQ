"""Permanent qualification of documentary payroll consistency."""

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

from src.track_a_legal.v1_conditional_payroll_business import (
    assess_conditional_payroll_business,
    _seniority,
)


def assess(args):
    # Retrouver le document original associe au contexte.
    context = args["conditional_context"]

    response = next(
        document["response"]
        for document in args["ds3_documents"]
        if document["response"]["document_id"]
        == context["document_id"]
    )

    return assess_conditional_payroll_business(
        ds3_response=response,
        ds5_exchanges=args["ds5_exchanges"],
        conditional_context=context,
    )


def test_original_documentary_conflicts(conditional_inputs):
    # Detecter les incoherences originales sans modifier les fixtures.
    args, _ = conditional_inputs
    before = deepcopy(args)

    result = assess(args)

    assert len(result["assessments"]) == 2
    assert result["no_detected_documentary_conflict"] is False

    for item in result["assessments"]:
        checks = {
            check["parameter"]: check["status"]
            for check in item["checks"]
        }

        assert checks["salaire_base_imprime"] == "mismatch"

        # D43 conserve 42 h, tandis que l'ancien DS3 retourne null.
        # Les deux versions doivent bloquer le conflit documentaire.
        hours = _d43_hours_field(args)["value"]

        assert hours in (None, "42", 42)

        expected_status = (
            "unsupported_documentary_value"
            if hours is None
            else "mismatch"
        )

        assert checks["regime_heures"] == expected_status
        assert "regime_heures" in item["blocking_parameters"]

        for field in (
            "date",
            "categorie",
            "degre",
            "mode_paie",
            "anciennete_annees",
            "primes_imprimees",
        ):
            assert checks[field] == "matched"

        assert checks["sous_categorie"] == "not_supplied"
        assert item["prime_classification_verified"] is False

        assert item["no_detected_documentary_conflict"] is False

    assert result["human_confirmation_verified"] is False
    assert result["official_authenticity_confirmed"] is False
    assert result["salary_debt"] is None
    assert result["legal_conclusion"] is None

    assert args == before

    print("ORIGINAL SALARY MISMATCH: DETECTED")
    print("UNSUPPORTED HOURS REGIME: DETECTED")
    print("BOTH PROFESSIONAL SCENARIOS: CHECKED")
    print("ORIGINAL INPUT MUTATION: NONE")


@pytest.mark.parametrize("parameter,value", [
    ("categorie", "9"),
    ("degre", "8"),
    ("mode_paie", "horaire"),
    ("date", "2026-04-01"),
    ("anciennete_annees", 10.0),
    ("primes_imprimees", []),
    ("primes_imprimees", [
        {"code": "prime_transport", "montant": "99.000"},
        {"code": "prime_presence", "montant": "36.000"},
    ]),
])
def test_modified_documentary_parameters(
    conditional_inputs,
    parameter,
    value,
):
    # Tester chaque parametre independamment.
    args, _ = conditional_inputs

    args["ds5_exchanges"][0]["request"]["params"][parameter] = value

    result = assess(args)
    first = result["assessments"][0]

    assert parameter in first["blocking_parameters"]
    assert first["no_detected_documentary_conflict"] is False


def test_documentary_seniority():
    # Reproduire exactement la proposition documentaire DS1.
    assert str(_seniority(
        "2019-09-01",
        "2026-03-01",
    )) == "6.495890"


def test_leap_year_seniority():
    # Verifier la convention locale du 29 fevrier.
    assert str(_seniority(
        "2020-02-29",
        "2021-02-28",
    )) == "1.000000"


def test_invalid_seniority_dates():
    # Refuser une embauche posterieure a la date de reference.
    with pytest.raises(ValueError):
        _seniority("2026-04-01", "2026-03-01")


@pytest.fixture
def coherent_business_inputs(conditional_inputs):
    # Construire une variante synthetique reservee aux tests metier.
    args, _ = deepcopy(conditional_inputs)

    context = args["conditional_context"]

    document = next(
        item for item in args["ds3_documents"]
        if item["response"]["document_id"] == context["document_id"]
    )

    fields = document["response"]["result"]["fields"]

    # Simuler un regime horaire explicitement lisible.
    fields["work_hours_regime"]["value"] = "48"
    fields["work_hours_regime"]["unreadable_reason"] = None

    # Aligner les parametres sur le salaire documentaire original.
    for exchange in args["ds5_exchanges"]:
        params = exchange["request"]["params"]
        params["salaire_base_imprime"] = fields["base_salary"]["value"]

    return args


def test_coherent_documentary_parameters(coherent_business_inputs):
    # Accepter les deux hypotheses si les valeurs concordent.
    args = coherent_business_inputs
    before = deepcopy(args)

    result = assess(args)

    assert len(result["assessments"]) == 2
    assert result["no_detected_documentary_conflict"] is True

    for item in result["assessments"]:
        assert item["blocking_parameters"] == []

        assert all(
            check["status"] in {"matched", "not_supplied"}
            for check in item["checks"]
        )

        assert item["prime_classification_verified"] is False

    assert result["human_confirmation_verified"] is False
    assert result["professional_consistency_verified"] is False
    assert result["official_authenticity_confirmed"] is False
    assert result["unit_conversion_performed"] is False
    assert result["lawyer_validated"] is False
    assert result["salary_debt"] is None
    assert result["legal_conclusion"] is None

    assert args == before

    print("COHERENT DOCUMENTARY SCENARIOS: ACCEPTED")


def test_prime_order_independence(coherent_business_inputs):
    # L'ordre des primes ne doit pas modifier leur comparaison.
    args = coherent_business_inputs

    for exchange in args["ds5_exchanges"]:
        exchange["request"]["params"]["primes_imprimees"].reverse()

    assert assess(args)["no_detected_documentary_conflict"] is True


def test_duplicate_prime_rejected(coherent_business_inputs):
    # Refuser une prime dupliquee meme si son montant est correct.
    args = coherent_business_inputs

    primes = args["ds5_exchanges"][0]["request"]["params"][
        "primes_imprimees"
    ]

    primes.append(deepcopy(primes[0]))

    result = assess(args)

    assert result["no_detected_documentary_conflict"] is False
    assert "primes_imprimees" in (
        result["assessments"][0]["blocking_parameters"]
    )


def test_conventional_hours_remain_separate(coherent_business_inputs):
    # Le regime conventionnel suppose ne remplace pas celui de la fiche.
    args = coherent_business_inputs

    context = args["conditional_context"]

    for scenario in context["scenarios"]:
        assert (
            scenario["parameter_states"]["regime_conventionnel"]["value"]
            == 42
        )

    assert assess(args)["no_detected_documentary_conflict"] is True

    # Remplacer les 48 heures imprimees par 42 doit etre detecte.
    args["ds5_exchanges"][0]["request"]["params"]["regime_heures"] = 42

    result = assess(args)

    assert result["no_detected_documentary_conflict"] is False
    assert "regime_heures" in (
        result["assessments"][0]["blocking_parameters"]
    )


@pytest.mark.parametrize("parameter", [
    "date",
    "categorie",
    "degre",
    "regime_heures",
    "mode_paie",
    "salaire_base_imprime",
])
def test_missing_required_parameter(
    coherent_business_inputs,
    parameter,
):
    # Refuser un scenario prive d'un parametre obligatoire.
    args = coherent_business_inputs

    params = args["ds5_exchanges"][0]["request"]["params"]
    params.pop(parameter)

    result = assess(args)

    checks = {
        item["parameter"]: item["status"]
        for item in result["assessments"][0]["checks"]
    }

    assert checks[parameter] == "required_parameter_missing"
    assert result["no_detected_documentary_conflict"] is False


@pytest.mark.parametrize("reference_date", [
    "2026-02-28",
    "2026-03-15",
    "invalid-date",
    None,
])
def test_invalid_case_reference_date(
    coherent_business_inputs,
    reference_date,
):
    # Refuser une periode incompatible avec la date du dossier.
    args = coherent_business_inputs

    args["conditional_context"]["case_reference_date"] = reference_date

    result = assess(args)

    assert result["no_detected_documentary_conflict"] is False

    for item in result["assessments"]:
        assert "documentary_period" in item["blocking_parameters"]


def test_calculation_outside_documentary_period(
    coherent_business_inputs,
):
    # Refuser une date de calcul hors periode documentaire.
    args = coherent_business_inputs

    args["ds5_exchanges"][0]["request"]["params"]["date"] = (
        "2026-04-01"
    )

    result = assess(args)

    assert result["no_detected_documentary_conflict"] is False

    assert "documentary_period" in (
        result["assessments"][0]["blocking_parameters"]
    )


def test_optional_subcategory_remains_optional(
    coherent_business_inputs,
):
    # Ne pas inventer une sous-categorie absente du bulletin.
    args = coherent_business_inputs

    for exchange in args["ds5_exchanges"]:
        exchange["request"]["params"].pop("sous_categorie", None)

    result = assess(args)

    assert result["no_detected_documentary_conflict"] is True


def test_valid_documentary_period(coherent_business_inputs):
    # Accepter une periode terminee a la date de reference.
    args = coherent_business_inputs

    before = deepcopy(args)
    result = assess(args)

    for item in result["assessments"]:
        checks = {
            check["parameter"]: check["status"]
            for check in item["checks"]
        }

        assert checks["documentary_period"] == "matched"

    assert result["no_detected_documentary_conflict"] is True
    assert args == before

    print("DOCUMENTARY PERIOD CONSISTENCY: VALID")
    print("REQUIRED PARAMETER COVERAGE: VALID")
    print("OPTIONAL SUBCATEGORY: PRESERVED")


def _d43_hours_field(args):
    # Retrouver le champ horaire du document associe.
    context = args["conditional_context"]

    document = next(
        item for item in args["ds3_documents"]
        if item["response"]["document_id"] == context["document_id"]
    )

    return document["response"]["result"]["fields"]["work_hours_regime"]


@pytest.mark.parametrize("hours", [40, 42, 48])
def test_d43_supported_documentary_regimes(
    coherent_business_inputs,
    hours,
):
    # Accepter uniquement les regimes documentaires pris en charge.
    args = coherent_business_inputs
    field = _d43_hours_field(args)

    field["value"] = str(hours)

    for exchange in args["ds5_exchanges"]:
        exchange["request"]["params"]["regime_heures"] = hours

    before = deepcopy(args)

    result = assess(args)

    assert result["no_detected_documentary_conflict"] is True

    for item in result["assessments"]:
        checks = {
            check["parameter"]: check["status"]
            for check in item["checks"]
        }

        assert checks["regime_heures"] == "matched"
        assert item["blocking_parameters"] == []

    assert result["unit_conversion_performed"] is False
    assert result["human_confirmation_verified"] is False
    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["salary_debt"] is None
    assert result["legal_conclusion"] is None

    # Verifier la preservation exacte des valeurs originales.
    assert args == before


@pytest.mark.parametrize("supplied", [40, 48])
def test_d43_rejects_documentary_hours_conversion(
    coherent_business_inputs,
    supplied,
):
    # Refuser toute substitution de 42 heures par 40 ou 48.
    args = coherent_business_inputs

    _d43_hours_field(args)["value"] = "42"

    for exchange in args["ds5_exchanges"]:
        exchange["request"]["params"]["regime_heures"] = supplied

    before = deepcopy(args)

    result = assess(args)

    assert result["no_detected_documentary_conflict"] is False

    for item in result["assessments"]:
        checks = {
            check["parameter"]: check["status"]
            for check in item["checks"]
        }

        assert checks["regime_heures"] == "mismatch"
        assert "regime_heures" in item["blocking_parameters"]

    assert result["unit_conversion_performed"] is False
    assert result["salary_debt"] is None
    assert args == before


@pytest.mark.parametrize("hours", ["35", "41", "43", "45"])
def test_d43_unsupported_regimes_remain_rejected(
    coherent_business_inputs,
    hours,
):
    # Refuser les autres regimes meme si DS3 et DS5 concordent.
    args = coherent_business_inputs

    _d43_hours_field(args)["value"] = hours

    for exchange in args["ds5_exchanges"]:
        exchange["request"]["params"]["regime_heures"] = int(hours)

    result = assess(args)

    assert result["no_detected_documentary_conflict"] is False

    for item in result["assessments"]:
        checks = {
            check["parameter"]: check["status"]
            for check in item["checks"]
        }

        assert checks["regime_heures"] == (
            "unsupported_documentary_value"
        )

        assert "regime_heures" in item["blocking_parameters"]


@pytest.mark.parametrize("scenario", [
    "low_confidence",
    "missing_citation",
    "foreign_citation",
    "unreadable_hours",
])
def test_d43_preserves_documentary_security(
    coherent_business_inputs,
    scenario,
):
    # Les 42 heures ne doivent pas contourner les controles existants.
    args = coherent_business_inputs

    field = _d43_hours_field(args)
    field["value"] = "42"

    for exchange in args["ds5_exchanges"]:
        exchange["request"]["params"]["regime_heures"] = 42

    if scenario == "low_confidence":
        field["confidence"] = 0.89

    elif scenario == "missing_citation":
        field["citation_id"] = None

    elif scenario == "foreign_citation":
        field["citation_id"] = "foreign-citation"

    elif scenario == "unreadable_hours":
        field["value"] = None
        field["unreadable_reason"] = "valeur_incoherente"

    before = deepcopy(args)

    # Une rejection structurelle ou metier doit bloquer le traitement.
    try:
        result = assess(args)
    except ValueError:
        assert args == before
        return

    assert result["no_detected_documentary_conflict"] is False

    for item in result["assessments"]:
        assert "regime_heures" in item["blocking_parameters"]

    assert result["unit_conversion_performed"] is False
    assert result["salary_debt"] is None
    assert result["legal_conclusion"] is None

    assert args == before
