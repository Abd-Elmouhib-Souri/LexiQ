"""Permanent integration tests for conditional payroll S7/S8."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.track_a_legal.v1_case_analysis import analyze_case_v1
from src.track_a_legal.v1_legal_deliverables_s7 import (
    generate_legal_deliverables_s7,
)
from src.track_a_legal.v1_legal_report_s8 import (
    generate_legal_report_s8,
)


@pytest.fixture
def inputs():
    # Charger les donnees synthetiques versionnables.
    root = Path(__file__).resolve().parents[3]

    bundle = json.loads(
        (Path(__file__).parent / "fixtures"
         / "ds1_conditional_handoff_v0.json").read_text(
            encoding="utf-8"
        )
    )

    cases = json.loads(
        (root / "data/mock_cards/track_a_case_cards_v1.json")
        .read_text(encoding="utf-8-sig")
    )

    context = bundle["conditional_payroll_context"]
    exchanges = bundle["ds5_exchanges"]

    # Aligner uniquement le dossier synthetique de qualification.
    request = deepcopy(cases[0])
    request["case_id"] = context["case_id"]

    analysis = analyze_case_v1(request)

    return request, analysis, exchanges, context


def build_s7(inputs):
    # Generer le livrable enrichi.
    _, analysis, exchanges, context = inputs

    return generate_legal_deliverables_s7(
        analysis,
        ds5_exchanges=exchanges,
        conditional_payroll_context=context,
    )


def build_s8(inputs, s7):
    # Reconstruire S8 depuis les entrees independantes.
    request, analysis, exchanges, context = inputs

    return generate_legal_report_s8(
        request,
        analysis,
        s7,
        conditional_payroll_context=context,
        conditional_ds5_exchanges=exchanges,
    )


def test_conditional_propagation(inputs):
    # Conserver le contexte sans transformation.
    s7 = build_s7(inputs)
    s8 = build_s8(inputs, s7)

    assert s7["conditional_payroll_context"] == inputs[3]
    assert s8["conditional_payroll_context"] == inputs[3]


def test_backward_compatibility(inputs):
    # Ne modifier aucun contenu juridique existant.
    request, analysis, exchanges, _ = inputs

    baseline_s7 = generate_legal_deliverables_s7(
        analysis, ds5_exchanges=exchanges
    )

    baseline_s8 = generate_legal_report_s8(
        request, analysis, baseline_s7
    )

    s7 = build_s7(inputs)
    s8 = build_s8(inputs, s7)

    for current, baseline in (
        (s7, baseline_s7),
        (s8, baseline_s8),
    ):
        assert {
            k: v for k, v in current.items()
            if k != "conditional_payroll_context"
        } == baseline

    assert len(s7["sections"]) == 5
    assert len(s8["sections"]) == 10


def test_original_exchanges_preserved(inputs):
    # Conserver integralement les echanges officiels.
    s8 = build_s8(inputs, build_s7(inputs))

    assessments = s8["ds5_salary_context"]["salary_assessments"]

    assert len(assessments) == len(inputs[2])

    for exchange, assessment in zip(inputs[2], assessments):
        assert assessment["original_request"] == exchange["request"]
        assert assessment["original_response"] == exchange["response"]


def test_copy_isolation(inputs):
    # Verifier l'absence de mutation des entrees et de S7.
    before = deepcopy(inputs)

    s7 = build_s7(inputs)
    s7_before = deepcopy(s7)

    s8 = build_s8(inputs, s7)

    s8["conditional_payroll_context"]["declared_issues"].append(
        "Modified"
    )

    assert inputs == before
    assert s7 == s7_before


def test_s7_requires_exchanges(inputs):
    # Refuser un contexte conditionnel sans echanges DS5.
    with pytest.raises(ValueError):
        generate_legal_deliverables_s7(
            inputs[1],
            conditional_payroll_context=inputs[3],
        )


@pytest.mark.parametrize("missing", [
    "context",
    "exchanges",
    "both",
])
def test_s8_requires_independent_inputs(inputs, missing):
    # S7 ne constitue jamais une source independante.
    request, analysis, exchanges, context = inputs
    s7 = build_s7(inputs)

    with pytest.raises(ValueError):
        generate_legal_report_s8(
            request,
            analysis,
            s7,
            conditional_payroll_context=(
                None if missing in ("context", "both") else context
            ),
            conditional_ds5_exchanges=(
                None if missing in ("exchanges", "both") else exchanges
            ),
        )


@pytest.mark.parametrize("mutation", [
    lambda d: d.pop("conditional_payroll_context"),
    lambda d: d.pop("ds5_salary_context"),
    lambda d: d["conditional_payroll_context"][
        "declared_issues"
    ].append("Modified"),
    lambda d: d["conditional_payroll_context"].update(
        document_id="foreign"),
    lambda d: d["conditional_payroll_context"]["scenarios"][0][
        "report_reservations"
    ][0].update(message_fr="Modified"),
    lambda d: d["conditional_payroll_context"].update(
        salary_claim="44.533"),
])
def test_manipulated_s7_rejected(inputs, mutation):
    # Refuser les suppressions et modifications du livrable.
    s7 = build_s7(inputs)
    mutation(s7)

    before = deepcopy(s7)

    with pytest.raises(ValueError):
        build_s8(inputs, s7)

    assert s7 == before


def test_incomplete_original_exchanges_rejected(inputs):
    # Refuser une couverture partielle des scenarios.
    request, analysis, exchanges, context = inputs

    with pytest.raises(ValueError):
        generate_legal_report_s8(
            request,
            analysis,
            build_s7(inputs),
            conditional_payroll_context=context,
            conditional_ds5_exchanges=exchanges[:1],
        )
