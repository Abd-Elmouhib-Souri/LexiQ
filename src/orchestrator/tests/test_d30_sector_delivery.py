"""Détection des libellés livrés par D30, sans injecter le secteur attendu."""

import json
from pathlib import Path

import pytest

from src.orchestrator.track_b_prompt import extract_track_b_prompt

ROOT = Path(__file__).resolve().parents[3]
SECTORS = [s for s in json.loads((ROOT / 'src/shared/sectors/sectors.v0.json').read_text(encoding='utf-8'))['sectors']
           if s['ds5_status'] == 'actif']


@pytest.mark.parametrize('sector', SECTORS, ids=[s['ds2_code'] for s in SECTORS])
@pytest.mark.parametrize('language', ['fr', 'ar'])
def test_delivered_full_label_extracts_the_expected_sector(sector, language):
    label = sector['label_' + language]
    question = (f"Calcule le salaire de base : {label}, catégorie 3, 3.5 ans d'ancienneté, au 2026-03-01."
                if language == 'fr' else
                f'احسب الأجر الأساسي في قطاع {label} الصنف 3 ثلاث سنوات ونصف أقدمية بتاريخ 2026-03-01')
    extracted = extract_track_b_prompt(question)
    assert extracted.params['secteur'] == sector['ds5_code']
    assert extracted.sector_clarification is False
    assert not extracted.missing


def test_frameworks_are_not_reported_as_missing_salary_sectors():
    from scripts.validate_ds1_post_stage_c import classify_d30_coverage
    registry = json.loads((ROOT / 'src/legal_retrieval/corpus/archive_sources.v0.json').read_text(encoding='utf-8'))['sources']
    current = classify_d30_coverage(registry, SECTORS)
    assert current['missing_d30_codes'] == []
    assert current['framework_codes_without_salary_grid'] == ['cadre', 'cadre_agricole']
    assert current['d30_eligible_sector_count'] == len(SECTORS)
    # État antérieur à #107 : sept liens prouvés, pas 49 grilles à ajouter.
    historical = classify_d30_coverage(registry, SECTORS[:7])
    assert len(historical['missing_d30_codes']) == 47
    assert not {'cadre', 'cadre_agricole'} & set(historical['missing_d30_codes'])
