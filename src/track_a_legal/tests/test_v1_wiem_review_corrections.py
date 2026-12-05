"""Permanent regression tests for Wiem's CASE-A-005 review."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.track_a_legal.v1_case_analysis import analyze_case_v1
from src.track_a_legal.v1_document_fact_validation import (
    classify_document_confidence,
)
from src.track_a_legal.v1_document_review_details import (
    build_document_review_details,
)
from src.track_a_legal.v1_legal_deliverables_s7 import (
    generate_legal_deliverables_s7,
)
from src.track_a_legal.v1_legal_report_s8 import (
    generate_legal_report_s8,
)
from src.track_a_legal.v1_handler import (
    handle_v1,
    _RESPONSE_VALIDATOR,
)


# Charger le scenario synthetique original.
@pytest.fixture
def case():
    root = Path(__file__).resolve().parents[3]

    data = json.loads(
        (root / "data/mock_cards/track_a_case_cards_v1.json")
        .read_text(encoding="utf-8-sig")
    )

    def find(node):
        if isinstance(node, dict):
            if node.get("case_id") == "CASE-A-005":
                return node
            for value in node.values():
                found = find(value)
                if found is not None:
                    return found
        elif isinstance(node, list):
            for item in node:
                found = find(item)
                if found is not None:
                    return found
        return None

    result = find(data)
    assert result is not None
    return result


# Generer les rapports sans modifier les donnees originales.
def reports(case, detailed=False):
    analysis = analyze_case_v1(case)

    s7 = generate_legal_deliverables_s7(
        analysis,
        document_review_request=case if detailed else None,
    )

    s8 = generate_legal_report_s8(
        case,
        analysis,
        s7,
        include_document_review_details=detailed,
    )

    return s7, s8


def section(report, section_id):
    return next(
        item["content"]
        for item in report["sections"]
        if item["section_id"] == section_id
    )


# R1 : conserver la tracabilite originale.
def test_r1_documentary_traceability(case):
    source = case["document_facts"][0]

    for report in reports(case, detailed=True):
        detail = report["document_review_details"][0]

        for key in (
            "fact_id", "subject_id", "evidence_id",
            "document_id", "field_name",
        ):
            assert detail[key] == source[key]

        assert detail["reported_value"] == source["value"]
        assert detail["official_authenticity_confirmed"] is False


# R2 : conserver les avertissements sans mutation.
def test_r2_original_warnings(case):
    original = deepcopy(case)

    s7, s8 = reports(case, detailed=True)

    for report in (s7, s8):
        assert report["document_review_details"][0][
            "original_warnings"
        ] == case["document_facts"][0]["warnings"]

    s7["document_review_details"][0]["original_warnings"].clear()

    assert s8["document_review_details"][0][
        "original_warnings"
    ] == original["document_facts"][0]["warnings"]

    assert case == original


# R3 : restituer les incertitudes sans inventer de contradiction.
def test_r3_uncertainties(case):
    _, s8 = reports(case)
    diagnostics = section(s8, "S8-09")

    assert len(diagnostics["documentary_uncertainties"]) == 1
    assert len(diagnostics["claim_reference_gaps"]) == 2
    assert diagnostics["contradictions"] == []

    uncertainty = diagnostics["documentary_uncertainties"][0]

    assert uncertainty["eligible_for_established_fact"] is False
    assert uncertainty["reasons"] == [
        "USER_NOT_CONFIRMED",
        "LOW_OR_MISSING_CONFIDENCE",
        "MISSING_CITATION",
    ]

    assert "confidence" not in uncertainty


# R4 : distinguer les deux categories de references.
def test_r4_event_evidence_links(case):
    _, s8 = reports(case)
    content = section(s8, "S8-07")

    assert content["explicit_event_evidence_links"] == []

    assert {
        (item["event_id"], item["evidence_id"])
        for item in content["timeline_source_links"]
    } == {
        ("EV1", "E1"),
        ("EV2", "E2"),
        ("EV3", "E3"),
    }

    assert all(
        item["independently_verified"] is False
        for item in content["timeline_source_links"]
    )


# R5 : tester les categories et les limites de confiance.
@pytest.mark.parametrize("value,expected", [
    (None, "MISSING_CONFIDENCE"),
    (0, "LOW_CONFIDENCE"),
    (0.89, "LOW_CONFIDENCE"),
    (0.899999, "LOW_CONFIDENCE"),
    (0.90, "ACCEPTABLE_CONFIDENCE"),
    (1, "ACCEPTABLE_CONFIDENCE"),
    (-0.1, "INVALID_CONFIDENCE"),
    (1.01, "INVALID_CONFIDENCE"),
    (True, "INVALID_CONFIDENCE"),
    ("invalid", "INVALID_CONFIDENCE"),
    (float("nan"), "INVALID_CONFIDENCE"),
    (float("inf"), "INVALID_CONFIDENCE"),
])
def test_r5_confidence_classification(value, expected):
    assert classify_document_confidence(value) == expected


def test_r5_confidence_report(case):
    _, s8 = reports(case)

    uncertainty = section(s8, "S8-09")[
        "documentary_uncertainties"
    ][0]

    assert uncertainty["confidence_status"] == "MISSING_CONFIDENCE"
    assert "LOW_OR_MISSING_CONFIDENCE" in uncertainty["reasons"]


# R6 : compter les faits declares, non les faits etablis.
@pytest.mark.parametrize("count", [0, 1, 2])
def test_r6_document_fact_counter(case, count):
    if count == 0:
        case["document_facts"] = []
    elif count == 2:
        fact = deepcopy(case["document_facts"][0])
        fact["fact_id"] = "FACT-A-005-002"
        case["document_facts"].append(fact)

    _, s8 = reports(case)

    assert section(s8, "S8-02")[
        "number_of_document_facts"
    ] == count


def test_r6_missing_document_facts(case):
    case.pop("document_facts", None)

    _, s8 = reports(case)

    assert section(s8, "S8-02")[
        "number_of_document_facts"
    ] == 0


# Protection : ne pas exposer les details par defaut.
def test_default_minimization(case):
    for report in reports(case):
        assert "document_review_details" not in report


# Protection : refuser une evaluation falsifiee.
def test_tampered_assessment(case):
    analysis = analyze_case_v1(case)

    analysis["document_fact_assessments"][0][
        "eligible_for_established_fact"
    ] = True

    with pytest.raises(ValueError):
        build_document_review_details(case, analysis)


# Protection : refuser une modification des details S7.
def test_tampered_review_details(case):
    analysis = analyze_case_v1(case)

    s7 = generate_legal_deliverables_s7(
        analysis,
        document_review_request=case,
    )

    s7["document_review_details"][0][
        "reported_value"
    ] = "2099-01-01"

    with pytest.raises(ValueError):
        generate_legal_report_s8(
            case, analysis, s7,
            include_document_review_details=True,
        )


# Protection : separer revue detaillee et projection minimisee.
@pytest.mark.parametrize(
    "option", ["ds3_documents", "ds3_mixed_documents"]
)
def test_conflicting_documentary_modes(case, option):
    analysis = analyze_case_v1(case)

    with pytest.raises(ValueError):
        generate_legal_deliverables_s7(
            analysis,
            document_review_request=case,
            ds3_request=case,
            **{option: []},
        )


# Protection : conserver le contrat officiel et la prudence juridique.
def test_official_contract_and_legal_safety(case):
    original = deepcopy(case)

    response = handle_v1(case)
    _RESPONSE_VALIDATOR.validate(response)

    assert response["status"] == "ok"
    assert response["result"]["legal_conclusion"] is None

    for report in reports(case, detailed=True):
        assert report["lawyer_validated"] is False
        assert report["legal_conclusion"] is None

    assert case == original
