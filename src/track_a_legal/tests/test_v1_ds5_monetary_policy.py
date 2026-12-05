"""Regression tests for DS4 monetary validation under D6/D108."""

from copy import deepcopy
from decimal import localcontext, ROUND_DOWN

import pytest

from src.track_a_legal.v1_ds5_contract import (
    _validate_monetary_consistency,
    _validate_monetary_status,
)


def build_inputs(printed, reference, difference, status):
    """Build isolated monetary validation inputs."""

    request = {
        "params": {
            "salaire_base_imprime": printed,
            "mode_paie": "mensuel",
        }
    }

    report = {
        "lignes": [{
            "rubrique": "salaire_base",
            "code": "salaire_base",
            "statut": status,
            "montant_imprime": printed,
            "montant_convention": reference,
            "difference": difference,
            "unite": "TND/mois",
            "motif": None,
        }]
    }

    return request, report


# Verify exact status and D6 rounding independently.
@pytest.mark.parametrize(
    "printed,reference,difference,status",
    [
        ("100.000", "100.0000", "0.000", "conforme"),
        ("100.000", "100.0004", "-0.000", "ecart"),
        ("100.000", "100.0005", "-0.001", "ecart"),
        ("100.000", "100.0006", "-0.001", "ecart"),
        ("100.001", "100.0006", "0.000", "conforme"),
        ("100.001", "100.0005", "0.001", "conforme"),
        ("100.001", "100.0004", "0.001", "conforme"),
        ("100.000", "100.001", "-0.001", "ecart"),
        ("100.001", "100.000", "0.001", "conforme"),
        ("100.000", "100.12345", "-0.123", "ecart"),
        ("100.000", "100.12350", "-0.124", "ecart"),
        ("100.000", "99.87650", "0.124", "conforme"),
    ],
)
def test_valid_d6_monetary_comparison(
    printed, reference, difference, status
):
    request, report = build_inputs(
        printed, reference, difference, status
    )

    original = deepcopy((request, report))

    _validate_monetary_consistency(request, report)
    _validate_monetary_status(report)

    assert (request, report) == original


# Reject incorrect differences and comparison statuses.
@pytest.mark.parametrize(
    "printed,reference,difference,status,error",
    [
        (
            "100.000", "100.0005", "0.000", "ecart",
            "incorrect monetary difference",
        ),
        (
            "100.000", "100.0004", "-0.001", "ecart",
            "incorrect monetary difference",
        ),
        (
            "100.000", "100.12350", "-0.123", "ecart",
            "incorrect monetary difference",
        ),
        (
            "100.000", "99.87650", "0.123", "conforme",
            "incorrect monetary difference",
        ),
        (
            "100.000", "100.0004", "-0.000", "conforme",
            "inconsistent monetary status",
        ),
        (
            "100.001", "100.0006", "0.000", "ecart",
            "inconsistent monetary status",
        ),
    ],
)
def test_rejects_invalid_monetary_comparison(
    printed, reference, difference, status, error
):
    request, report = build_inputs(
        printed, reference, difference, status
    )

    original = deepcopy((request, report))

    with pytest.raises(ValueError, match=error):
        _validate_monetary_consistency(request, report)
        _validate_monetary_status(report)

    assert (request, report) == original


# Accept equivalent signed zeros without rewriting the payload.
@pytest.mark.parametrize("difference", ["0.000", "-0.000"])
def test_signed_zero_equivalence(difference):
    request, report = build_inputs(
        "100.000", "100.0004", difference, "ecart"
    )

    _validate_monetary_consistency(request, report)
    _validate_monetary_status(report)

    assert report["lignes"][0]["difference"] == difference


# Protect D6 against external decimal context configuration.
def test_external_decimal_context_does_not_change_d6():
    request, report = build_inputs(
        "123456789012345678901234567890.000",
        "123456789012345678901234567890.0005",
        "-0.001",
        "ecart",
    )

    with localcontext() as context:
        context.prec = 6
        context.rounding = ROUND_DOWN

        _validate_monetary_consistency(request, report)
        _validate_monetary_status(report)

        assert context.prec == 6
        assert context.rounding == ROUND_DOWN


# Preserve numerical differences without establishing compliance.
def test_different_regime_remains_non_verifiable():
    request, report = build_inputs(
        "100.000", "100.0005", "-0.001", "non_verifiable"
    )

    line = report["lignes"][0]
    line["motif"] = {"code": "REGIME_DIFFERENT"}

    _validate_monetary_consistency(request, report)
    _validate_monetary_status(report)

    assert line["statut"] == "non_verifiable"
    assert line["difference"] == "-0.001"


# Never calculate differences across incompatible units.
def test_rejects_difference_across_incompatible_units():
    request, report = build_inputs(
        "100.000", "100.0005", "-0.001", "non_verifiable"
    )

    line = report["lignes"][0]
    line["motif"] = {"code": "UNITE_DIFFERENTE"}
    line["unite"] = "TND/heure"

    with pytest.raises(
        ValueError,
        match="difference across incompatible units",
    ):
        _validate_monetary_consistency(request, report)


@pytest.mark.parametrize(
    "printed,reference,difference,status",
    [
        ("0.417", "0.416666", "0.000", "conforme"),
        ("0.416", "0.416666", "-0.001", "ecart"),
        ("0.417", "0.416500", "0.001", "conforme"),
        ("0.416", "0.416500", "-0.001", "ecart"),
    ],
)
def test_p05_exact_prime_reference(
    printed, reference, difference, status
):
    # Comparer des montants synthetiques sans arrondi intermediaire.
    request, report = build_inputs(
        printed, reference, difference, status
    )

    request["params"]["primes_imprimees"] = [
        {"code": "test_prime", "montant": printed}
    ]

    line = report["lignes"][0]
    line.update(
        rubrique="prime",
        code="test_prime",
        unite="TND/jour",
    )

    original = deepcopy((request, report))

    _validate_monetary_consistency(request, report)
    _validate_monetary_status(report)

    assert (request, report) == original
    assert line["montant_convention"] == reference
    assert line["montant_imprime"] == printed

    print("EXACT PRIME REFERENCE: PRESERVED")


@pytest.mark.parametrize(
    "mutation,error",
    [
        ("printed_amount", "printed prime amount mismatch"),
        ("duplicate_code", "duplicate printed prime code"),
        ("foreign_unit", "unsupported difference unit"),
        ("incompatible_unit", "difference across incompatible units"),
    ],
)
def test_p05_reject_invalid_prime_monetary_data(
    mutation, error
):
    # Refuser les alterations des montants et des unites.
    request, report = build_inputs(
        "0.417", "0.416666", "0.000", "conforme"
    )

    request["params"]["primes_imprimees"] = [
        {"code": "test_prime", "montant": "0.417"}
    ]

    line = report["lignes"][0]
    line.update(
        rubrique="prime",
        code="test_prime",
        unite="TND/jour",
    )

    if mutation == "printed_amount":
        line["montant_imprime"] = "0.418"

    elif mutation == "duplicate_code":
        request["params"]["primes_imprimees"].append(
            deepcopy(request["params"]["primes_imprimees"][0])
        )

    elif mutation == "foreign_unit":
        line["unite"] = "EUR/jour"

    elif mutation == "incompatible_unit":
        line["motif"] = {"code": "UNITE_DIFFERENTE"}
        line["statut"] = "non_verifiable"

    original = deepcopy((request, report))

    with pytest.raises(ValueError, match=error):
        _validate_monetary_consistency(request, report)

    assert (request, report) == original

    print("P0.5 REJECTED:", mutation)
