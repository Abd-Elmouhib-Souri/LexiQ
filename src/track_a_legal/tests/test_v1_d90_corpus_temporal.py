"""D90 temporal regression tests using original corpus metadata."""

import json
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path

import pytest

from src.track_a_legal.v1_legal_source_validation import (
    assess_legal_source,
    assess_legal_source_temporally,
)
from src.track_a_legal.v1_temporal_consistency import (
    check_temporal_consistency,
)


@pytest.mark.parametrize("number,expected_date,expected_origin", [
    (28, "2002-07-01", "avenant:7:decret_ou_loi"),
    (50, "2016-08-01", "avenant:14:nombre_orphelin"),
    (51, "2016-08-01", "avenant:14:nombre_orphelin"),
])
def test_d90_temporal_metadata(
    number, expected_date, expected_origin
):
    # Charger les metadonnees originales du corpus.
    corpus = Path(
        "data/processed/legal_corpus/legal_articles.jsonl"
    )

    rows = [
        json.loads(line)
        for line in corpus.read_text(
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
    original_row = deepcopy(row)

    # Verifier les corrections D90 enregistrees.
    assert row["effective_from"] == expected_date
    assert row["effective_from_origin"] == expected_origin
    assert row["effective_to"] is None
    assert row["status"] == "en_vigueur"

    # Projection locale de qualification, pas une reponse LIVE.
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

    original_source = deepcopy(source)

    assert assess_legal_source(source)[
        "eligible_for_legal_support"
    ] is True

    assert check_temporal_consistency(source) == []

    # Construire trois dates de reference distinctes.
    start = date.fromisoformat(expected_date)
    before = (start - timedelta(days=1)).isoformat()

    scenarios = [
        (before, True),
        (expected_date, False),
        ("2026-03-01", False),
    ]

    for reference_date, not_yet_effective in scenarios:
        result = assess_legal_source_temporally(
            source,
            reference_date,
        )

        assert (
            "NOT_YET_EFFECTIVE" in result["reasons"]
        ) == not_yet_effective

        # Une date coherente ne certifie pas l'applicabilite.
        assert result["temporal_eligibility"] == "not_confirmed"
        assert result["eligible_for_legal_conclusion"] is False

        print(
            "ARTICLE:", number,
            "REFERENCE DATE:", reference_date,
            "NOT YET EFFECTIVE:", not_yet_effective,
        )

    assert source == original_source
    assert row == original_row

    print("D90 METADATA PRESERVED:", identifier)
    print("EFFECTIVE DATE:", expected_date)
    print("EFFECTIVE DATE ORIGIN:", expected_origin)
    print("AUTOMATIC LEGAL CONCLUSION: NONE")
