import json
from pathlib import Path
from copy import deepcopy

import pytest

from src.track_a_legal.v1_legal_source_validation import (
    assess_legal_source,
    assess_legal_source_temporally,
)


@pytest.mark.parametrize("number", [38, 39, 40, 41, 55])
def test_repealed_corpus_article_is_not_legal_support(number):
    path = Path(
        "data/processed/legal_corpus/legal_articles.jsonl"
    )

    rows = [
        json.loads(line)
        for line in path.read_text(
            encoding="utf-8-sig"
        ).splitlines()
        if line.strip()
    ]

    identifier = (
        f"CCS-CONSTRUCTION-METALLIQUE-ART-{number}-v1"
    )

    matches = [
        row for row in rows
        if row["article_id"] == identifier
    ]

    assert len(matches) == 1

    row = matches[0]

    assert row["status"] == "abroge"
    assert row["citable"] is True
    assert row["effective_to"] is None

    # Projection locale de test des donnees du corpus.
    source = {
        "article_id": identifier,
        "source_id": identifier,
        "reference": row["article_label"],
        "text": row["text"],
        "citation": {
            "citation_id": f"TEST-{identifier}",
            "document": row["source_id"],
            "page": row["page_start"],
            "exact_excerpt": row["text"],
        },
        "effective_date": row["effective_from"],
        "effective_from": row["effective_from"],
        "effective_to": row["effective_to"],
        "validity_status": row["status"],
    }

    original = deepcopy(source)

    assessment = assess_legal_source(source)

    assert assessment["eligible_for_legal_support"] is False
    assert "REPEALED_SOURCE_NOT_LEGAL_SUPPORT" in assessment["reasons"]

    # Verifier les situations historiques et actuelles.
    for reference_date in ("1990-01-01", "2026-03-01"):
        temporal = assess_legal_source_temporally(
            source,
            reference_date,
        )

        assert temporal["eligible_for_legal_conclusion"] is False
        assert temporal["temporal_eligibility"] == "not_confirmed"
        assert temporal["validity_status_reported"] == "abroge"

    assert source == original

    print("REPEALED ARTICLE EXCLUDED:", number)

from src.track_a_legal.tests.test_v1_case_analysis import (
    make_valid_request,
)
from src.track_a_legal.v1_handler import handle_v1
from src.track_a_legal.v1_case_analysis import analyze_case_v1
from src.track_a_legal.v1_legal_deliverables_s7 import (
    generate_legal_deliverables_s7,
)
from src.track_a_legal.v1_legal_report_s8 import (
    generate_legal_report_s8,
)


@pytest.fixture
def mixed_corpus_request():
    # Charger cinq articles abroges et un controle positif.
    rows = [
        json.loads(line)
        for line in Path(
            "data/processed/legal_corpus/legal_articles.jsonl"
        ).read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]

    index = {row["article_id"]: row for row in rows}

    request = make_valid_request()
    request["legal_sources"] = []

    for number in (23, 38, 39, 40, 41, 55):
        identifier = (
            f"CCS-CONSTRUCTION-METALLIQUE-ART-{number}-v1"
        )

        row = index[identifier]

        # Projection de test, sans modifier le corpus original.
        request["legal_sources"].append({
            "article_id": identifier,
            "source_id": identifier,
            "reference": row["article_label"],
            "text": row["text"],
            "citation": {
                "citation_id": f"TEST-{identifier}",
                "document": row["source_id"],
                "page": row["page_start"],
                "exact_excerpt": row["text"],
            },
            "effective_date": row["effective_from"],
            "effective_from": row["effective_from"],
            "effective_to": row["effective_to"],
            "validity_status": row["status"],
        })

    # Eviter les references residuelles du dossier synthetique.
    for claim in request["claims"]:
        claim["legal_source_ids"] = []

    return request


@pytest.mark.parametrize("pdf_mode", [False, True])
def test_repealed_sources_in_handler(
    mixed_corpus_request, pdf_mode, tmp_path
):
    request = mixed_corpus_request
    original = deepcopy(request)

    response = handle_v1(
        request,
        pdf_root=str(tmp_path) if pdf_mode else None,
    )

    assert response["status"] == "ok"

    used = set(response["result"]["legal_sources_used"])

    repealed = {
        item["article_id"]
        for item in request["legal_sources"]
        if item["validity_status"] == "abroge"
    }

    assert len(repealed) == 5
    assert not used.intersection(repealed)

    # Sans verification PDF, le controle positif reste present.
    if not pdf_mode:
        assert used == {
            "CCS-CONSTRUCTION-METALLIQUE-ART-23-v1"
        }

    assert response["result"]["legal_conclusion"] is None
    assert request == original

    print("PDF MODE:", pdf_mode)
    print("REPEALED SOURCES USED: 0/5")
    print("ORIGINAL REQUEST: PRESERVED")


def test_repealed_sources_in_reports(mixed_corpus_request):
    request = mixed_corpus_request
    original = deepcopy(request)

    analysis = analyze_case_v1(request)

    s7 = generate_legal_deliverables_s7(analysis)

    s8 = generate_legal_report_s8(
        request, analysis, s7
    )

    expected = {
        item["source_id"]: item["validity_status"]
        for item in request["legal_sources"]
    }

    collections = {
        "ANALYSIS": analysis["legal_source_assessments"],
        "S7": s7["sections"][2]["content"],
        "S8": s8["sections"][7]["content"],
    }

    for label, items in collections.items():
        indexed = {item["source_id"]: item for item in items}

        # Toutes les references restent tracables.
        assert len(items) == len(expected)
        assert set(indexed) == set(expected)

        excluded = 0

        for identifier, status in expected.items():
            item = indexed[identifier]

            if status == "abroge":
                assert item["eligible_for_legal_support"] is False

                assert (
                    "REPEALED_SOURCE_NOT_LEGAL_SUPPORT"
                    in item["reasons"]
                )

                excluded += 1

            else:
                # Admissibilite textuelle, pas validation juridique.
                assert item["eligible_for_legal_support"] is True

        assert excluded == 5

        print(label, "REPEALED SUPPORT EXCLUDED:", excluded)
        print(label, "SOURCE TRACEABILITY:", len(indexed))

    for report in (s7, s8):
        assert report["lawyer_validated"] is False
        assert report["legal_conclusion"] is None

    assert request == original

    print("DOCUMENTARY REFERENCES: PRESERVED")
    print("LEGAL CONCLUSION: NONE")
    print("LAWYER VALIDATION: FALSE")
