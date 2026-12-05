"""Variantes indépendantes des formulations exactes du lot D110."""

import pytest

from src.orchestrator.payroll_scope import payroll_scope_refusal
from src.orchestrator.track_b_prompt import extract_track_b_prompt
from src.orchestrator.web_app import chat


@pytest.mark.parametrize('question', [
    'Calcule la cotisation CNSS pour 800 TND.',
    'ما هي شرائح الضريبة على الدخل لسنة 2025؟',
    'Quelle indemnité de licenciement pour une ancienneté de 18 ans ?',
    'Convertissez le salaire mensuel en salaire horaire.',
    'كم يساوي في الشهر الاجر بالساعة؟',
])
def test_unserved_calculations_have_bilingual_motives_without_amounts(question):
    result = chat({'message': question, 'language': 'fr'})
    assert result['user_response']['status'] == 'refused'
    assert result['user_response']['message_fr']
    assert result['user_response']['message_ar']
    assert result['answer'] is None
    assert result['citations'] == []
    assert result['route']['agent'] is None


@pytest.mark.parametrize('question', [
    'Analyse cette facture', 'حلل هذه الفاتورة',
    'Quel article juridique régit les congés ?',
    'Explique le texte légal sur la CNSS.',
    'Calcule le salaire de base BTP au 2024-06-01.',
    'Génération du rapport de conformité',
])
def test_scope_guard_does_not_block_other_capabilities(question):
    assert payroll_scope_refusal(question) is None


def test_arabic_hourly_worker_with_explicit_month_and_sector():
    extracted = extract_track_b_prompt('كم أجر الساعة لعامل عرضي من الصنف 2 في البناء والأشغال العمومية في جويلية 2023؟')
    assert extracted.missing == ()
    assert extracted.params == {
        'secteur': 'BATIMENT_TRAVAUX_PUBLICS', 'population': 'ouvriers_occasionnels',
        'categorie': '2', 'date': '2023-07-01',
    }


def test_hire_date_uses_existing_seniority_convention():
    extracted = extract_track_b_prompt('Salaire de base agent administratif métallurgie et bâtiment catégorie 3, entré le 1er septembre 2019, pour mars 2026')
    assert extracted.params['anciennete_annees'] == 6.49589
    assert extracted.params['date'] == '2026-03-01'


def test_missing_date_and_ambiguous_sector_are_not_guessed():
    assert extract_track_b_prompt('SMIG mensuel 48 heures').missing == ('date',)
    assert extract_track_b_prompt('Prime de transport métallurgie en mars 2026').sector_clarification
    assert extract_track_b_prompt('Prime de transport textile et BTP en juin 2024').sector_clarification


def test_multiple_periods_need_clarification():
    assert 'date' in extract_track_b_prompt('SMIG mensuel 48 heures juin 2024 et juillet 2025').missing
    assert 'date' in extract_track_b_prompt('SMIG mensuel 48 heures 2024-06-01 et 2025-07-01').missing
    assert 'date' in extract_track_b_prompt('SMIG mensuel 48 heures 2024-02-31').missing


@pytest.mark.parametrize('question,language', [
    ('كم هو الأجر الأدنى المضمون الشهري لنظام 48 ساعة في الأسبوع في نوفمبر 2026؟', 'ar'),
    ('Quel est le SMIG horaire pour le régime de 40 heures en novembre 2026 ?', 'fr'),
    ('Prime de transport construction métallique groupe cadres en juin 2024 ?', 'fr'),
])
def test_explicit_date_and_sector_variants_reach_real_track_b(question, language):
    result = chat({'message': question, 'language': language, 'card_id': 'company-demo-001'})
    assert result['user_response']['status'] == 'success'
    assert result['route']['agent'] == 'track_b_accounting'
    assert result['answer']['amount'] is not None
    assert any(c.get('page') and c.get('source_file') for c in result['citations'])


@pytest.mark.parametrize('question,language,expected', [
    ('كم هو الأجر الأدنى المضمون الشهري لنظام 48 ساعة في الأسبوع بتاريخ 1 نوفمبر 2026؟', 'ar', {'mode': 'mensuel', 'regime_heures': 48, 'date': '2026-11-01'}),
    ('Quel est le SMIG horaire pour le régime de 40 heures au 1er novembre 2026 ?', 'fr', {'mode': 'horaire', 'regime_heures': 40, 'date': '2026-11-01'}),
    ("Quelle est la prime de transport d'un agent d'exécution dans la construction métallique en mars 2026 ?", 'fr', {'secteur': 'METALLURGIE_BATIMENT', 'code': 'prime_transport', 'groupe': 'execution_et_maitrise', 'date': '2026-03-01'}),
])
def test_ds5_corrected_protocol_questions(question, language, expected):
    from src.orchestrator.hybrid_dispatcher import HybridSpecialistDispatcher
    calls = []
    dispatcher = HybridSpecialistDispatcher()

    def record(payload):
        calls.append(payload)
        return dispatcher(payload)

    result = chat({'message': question, 'language': language, 'card_id': 'company-demo-001'}, dispatcher=record)
    assert result['user_response']['status'] == 'success'
    assert calls[0]['params']['track_b_request']['params'] == expected
    assert result['answer']['amount'] is not None
    assert any(c.get('source_file') and c.get('page') for c in result['citations'])


def test_execution_group_alias_is_sector_specific():
    extracted = extract_track_b_prompt("Prime de transport d'un agent d'exécution textile au 2026-03-01")
    assert 'groupe' not in extracted.params


@pytest.mark.parametrize('question', ['SMIG mensuel 48 heures', 'كم هو الأجر الأدنى المضمون الشهري لنظام 48 ساعة؟'])
def test_missing_date_is_explained_without_calling_track_b(question):
    def forbidden(_):
        pytest.fail('No specialist should run without an explicit date')

    result = chat({'message': question, 'language': 'fr', 'card_id': 'company-demo-001'}, dispatcher=forbidden)
    assert result['user_response']['status'] == 'clarification_required'
    assert 'date' in result['user_response']['message_fr']


@pytest.mark.parametrize('question', [
    'حلل وثيقة الأجر الأساسي',
    'ما هو الفصل المتعلق بالأجر الأساسي؟',
    'ما هي حقوق العامل في الأجر الأساسي حسب مجلة الشغل؟',
])
def test_arabic_salary_wording_does_not_override_document_or_legal_intent(question):
    from src.orchestrator.intent import parse_message
    from src.orchestrator.models import Intent
    assert parse_message(question).intent is not Intent.PAYROLL_CALCULATION


@pytest.mark.parametrize('question', [
    'ما هي حقوق العامل في الرخصة السنوية حسب مجلة الشغل؟',
    'Combien de jours de congé annuel prévoit le code du travail ?',
    "Quels sont les droits d'une salariée en congé de maternité selon la convention collective du textile ?",
    'Que prévoit la convention collective des banques sur les heures supplémentaires ?',
    "L'employeur doit-il affilier ses salariés à la CNSS ?",
    "Que dit la convention collective sur l'augmentation des salaires ?",
    'Quel est le montant de TVA sur cette facture ?',
    'Vérifie le net à payer de ce bulletin de paie scanné',
])
def test_reviewed_legal_and_document_questions_are_not_payroll_refusals(question):
    calls = []

    def specialist(payload):
        calls.append(payload)
        return {'status': 'success', 'data': {'text': 'Réponse de recherche de test.'},
                'citations': [{'source_file': 'test.pdf', 'page': 1}], 'error': None}

    response = chat({'message': question, 'language': 'ar' if 'حقوق' in question else 'fr',
                     'card_id': 'company-demo-001'}, dispatcher=specialist)
    assert response['user_response']['code'] != 'OUT_OF_SCOPE'
    assert not any(call['agent'] == 'track_b_accounting' for call in calls)
    if 'مجلة الشغل' in question or 'code du travail' in question:
        assert response['user_response']['status'] == 'success'
        assert response['route']['agent'] == 'legal_retrieval'


@pytest.mark.parametrize('question', [
    "Prime de transport d'un cadre du textile embauché en juin 2024 ?",
    "Salaire de base d'un mensuel du textile, catégorie 2, 5 ans et demi d'ancienneté, entré dans ce poste en juin 2024 ?",
    "Quel est le salaire de base d'un agent administratif de catégorie 3 dans la métallurgie et le bâtiment, entré le 1er septembre 2019 ?",
    'SMIG mensuel 48 heures pour un salarié recruté le 2020-04-03',
    'SMIG mensuel 48 heures pour une salariée engagée au 1er janvier 2023',
    'SMIG mensuel 48 heures pour un salarié embauché pour juin 2024',
    'Prime de transport textile pour un cadre dont la date de recrutement est juin 2024',
    'Prime de transport textile pour un cadre en poste depuis juin 2024',
    'كم هو الأجر الأدنى المضمون الشهري لنظام 48 ساعة لعامل انتدب بتاريخ 1 جوان 2024؟',
])
def test_employment_dates_are_not_calculation_periods(question):
    def forbidden(_):
        pytest.fail('An employment date cannot authorize a payroll calculation')

    extracted = extract_track_b_prompt(question)
    assert 'date' in extracted.missing
    assert 'date' not in extracted.params
    result = chat({'message': question, 'language': 'fr', 'card_id': 'company-demo-001'}, dispatcher=forbidden)
    assert result['user_response']['status'] == 'clarification_required'


def test_hire_date_and_explicit_calculation_month_keep_distinct_roles():
    extracted = extract_track_b_prompt("Salaire de base d'un agent administratif construction métallique, catégorie 3, embauché le 1er septembre 2019, pour mars 2026")
    assert extracted.params['date'] == '2026-03-01'
    assert extracted.params['anciennete_annees'] == 6.49589


def test_hire_month_does_not_invent_a_day_or_seniority():
    extracted = extract_track_b_prompt("Salaire de base agent administratif construction métallique, catégorie 3, embauché en septembre 2019, pour mars 2026")
    assert extracted.params['date'] == '2026-03-01'
    assert 'anciennete_annees' in extracted.missing
    assert 'anciennete_annees' not in extracted.params


@pytest.mark.parametrize('question', [
    'Quelle prime de transport prévoit la convention-cadre agricole ?',
    'Quel salaire selon la convention-cadre agricole ?',
    'كم أجر عامل فلاحي حسب الاتفاقية المشتركة الإطارية في القطاع الفلاحي؟',
])
def test_agricultural_refusal_does_not_recommend_non_agricultural_smig(question):
    refusal = payroll_scope_refusal(question)
    if refusal:
        assert 'SMIG' not in refusal['message_fr']
        assert 'SMIG' not in refusal['message_ar']


@pytest.mark.parametrize('question', [
    "Quel équivalent mensuel pour ce taux horaire de 3 TND ?",
    'ما يعادل هذا الأجر بالساعة شهريا؟',
    'Dans le BTP, combien payer les cadres supérieurs ?',
    'Construction métallique : quel salaire pour un ouvrier agricole ?',
])
def test_scope_families_accept_different_wording_and_word_order(question):
    assert payroll_scope_refusal(question) is not None
