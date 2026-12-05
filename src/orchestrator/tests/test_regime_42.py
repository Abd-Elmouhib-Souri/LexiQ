"""Préparation D43 : réponse DS3 future simulée, validation réelle DS1 et moteur DS5 local."""

from copy import deepcopy

import pytest

from src.orchestrator import web_app as web
from src.orchestrator.document_conformity import build_report_params
from src.orchestrator.document_to_track_b import build_payroll_prefill
from src.orchestrator.tests.test_document_conformity import document_review, report


def future_hours(response, value='42'):
    # La pièce native imprime déjà 42 h ; utiliser sa vraie citation, sans contourner
    # DS3Response ni la vérification de provenance de l'adaptateur DS1.
    citation = next(c for c in response['citations'] if '42 h/semaine' in c['excerpt'])
    response['result']['fields']['work_hours_regime'].update(
        value=value, confidence=1.0, citation_id=citation['citation_id'], unreadable_reason=None)
    response['warnings'] = [w for w in response['warnings'] if 'work_hours_regime' not in w]
    response['result']['complete'] = not any(
        f.get('unreadable_reason') in {'valeur_incoherente', 'zone_illisible'}
        for f in response['result']['fields'].values())


def test_future_42_response_is_reviewable_and_report_preserves_42(document_review):
    review_id = document_review(transform=future_hours)
    review = web._DOCUMENT_REVIEWS[review_id]
    assert review['source_verified'] is True
    assert 'work_hours_regime' in review['confirmed_fields']
    response = report(review_id)
    assert response['status'] == 'success', response
    assert response['rapport']['fiche']['regime_heures'] == 42
    assert response['rapport']['fiche']['anciennete_annees'] == 6.49589
    salary = next(line for line in response['rapport']['lignes'] if line['rubrique'] == 'salaire_base')
    assert salary['statut'] == 'conforme'
    assert salary['montant_imprime'] == salary['montant_convention'] == '641.013'
    assert salary['motif'] is None
    assert not any('Régime horaire de la fiche non lu' in h for h in salary['hypotheses_fr'])
    assert not any(c['champ'] == 'regime_heures' for c in response['rapport']['champs_manquants'])
    smig = next(line for line in response['rapport']['lignes'] if line['rubrique'] == 'smig')
    assert smig['statut'] == 'non_verifiable' and smig['montant_convention'] is None


def test_42_does_not_offer_smig_and_base_salary_still_works(document_review, monkeypatch):
    review_id = document_review(transform=future_hours)
    review = web._DOCUMENT_REVIEWS[review_id]
    assert all(c['operation'] != 'smig' for c in review['ds5_prefill']['candidates'])
    salary = web.calculate_from_document_review({'review_id': review_id, 'operation': 'salaire_base',
        'user_inputs': {'population': 'admin_tech', 'anciennete_annees': '6.49589'}})
    assert salary['result']['montant'] == '641.013'
    assert salary['salary_comparison_warning'] is None
    monkeypatch.setattr(web, 'TrackBAdapter', lambda: pytest.fail('No SMIG tool call at 42 h'))
    assert web.calculate_from_document_review({'review_id': review_id, 'operation': 'smig',
                                              'user_inputs': {}})['error'] == 'operation_not_available'


@pytest.mark.parametrize('hours', ['40', '42', '48'])
def test_report_forwards_supported_documentary_hours_without_conversion(document_review, hours):
    # Valeurs contrôlées pour la frontière du mapper, pas un nouveau test d'extraction.
    review_id = document_review(transform=future_hours)
    review = deepcopy(web._DOCUMENT_REVIEWS[review_id])
    review['fields']['work_hours_regime']['value'] = hours
    review['pay_lines'] = []
    params = build_report_params(review, {'track_b_defaults': {'secteur': 'METALLURGIE_BATIMENT'}}, {}, ['fiche_de_paie'])
    assert params['regime_heures'] == int(hours)
    prefill = build_payroll_prefill(fields=review['fields'], confirmed_fields=review['confirmed_fields'],
                                    company_sector='METALLURGIE_BATIMENT')
    assert any(c['operation'] == 'smig' for c in prefill['candidates']) is (hours in {'40', '48'})


@pytest.mark.parametrize('hours', ['41', '43', '42.0', '42 h/semaine'])
def test_report_rejects_unsupported_or_unnormalized_hours(document_review, hours):
    review_id = document_review(transform=future_hours)
    review = deepcopy(web._DOCUMENT_REVIEWS[review_id])
    review['fields']['work_hours_regime']['value'] = hours
    with pytest.raises(ValueError, match='Unusable hours regime'):
        build_report_params(review, {'track_b_defaults': {'secteur': 'METALLURGIE_BATIMENT'}}, {}, ['fiche_de_paie'])


@pytest.mark.parametrize('reason', ['low_confidence', 'unconfirmed', 'null', 'foreign_citation'])
def test_42_never_bypasses_documentary_admissibility(document_review, reason):
    review_id = document_review(transform=future_hours)
    review = deepcopy(web._DOCUMENT_REVIEWS[review_id])
    if reason == 'low_confidence':
        review['fields']['work_hours_regime']['confidence'] = 0.896
    elif reason == 'unconfirmed':
        review['confirmed_fields'].discard('work_hours_regime')
    elif reason == 'null':
        review['fields']['work_hours_regime'].update(value=None, citation_id=None, unreadable_reason='valeur_incoherente')
    else:
        review['fields']['work_hours_regime']['citation_id'] = 'foreign'
    review['pay_lines'] = []
    params = build_report_params(review, {'track_b_defaults': {'secteur': 'METALLURGIE_BATIMENT'}}, {}, ['fiche_de_paie'])
    assert 'regime_heures' not in params


def null_hours(response):
    # Régime non lu (DS3 avant D43, ou valeur hors 40/42/48) : DS1 doit rester compatible.
    response['result']['fields']['work_hours_regime'].update(
        value=None, confidence=0.0, citation_id=None, unreadable_reason='valeur_incoherente')
    response['result']['complete'] = False


def test_ds3_null_regime_remains_compatible(document_review):
    review_id=document_review(transform=null_hours)
    assert web._DOCUMENT_REVIEWS[review_id]['fields']['work_hours_regime']['value'] is None
    response=report(review_id)
    assert response['code']=='INCOMPLETE_DS3_READING'
    assert response['rapport'] is None
