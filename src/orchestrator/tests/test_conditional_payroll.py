"""Pièce DS4 synthétique distincte de fiche 01 ; Gemini simulé, DS5 local réel."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from src.document_intelligence.evaluation.fictive_documents import DOCS, Value, golden_case, write_pdf
from src.document_intelligence.reading.pdf_natif import read_pdf
from src.document_intelligence.service import handle_request
from src.document_intelligence.tests.test_document_intelligence_gemini import FakeClient, _output_json
from src.document_intelligence.tests.test_document_intelligence_golden import _perfect_gemini
from src.orchestrator.case_integration import CaseIntegrationWorkflow, CaseWorkflowError
from src.orchestrator.card_repository import MockCardRepository
from src.orchestrator.models import ActiveContext, CardType, UserIdentity
from src.orchestrator.conditional_payroll import attach_conditional_responses
from src.track_b_accounting.contract.handler import handle as accounting

ROOT = Path(__file__).resolve().parents[3]


def annotation(value, status='hypothesis'):
    return {'value': value, 'status': status, 'origin': 'utilisateur', 'reference': 'Déclaration de test, à confirmer'}


@pytest.fixture
def dossier(tmp_path):
    scenario = json.loads((ROOT / 'data/mock_cards/orchestrator_case_e2e_demo.json').read_text(encoding='utf-8'))
    card = scenario['card']
    card['card_id'] = 'case-ds4-conditional-payroll'
    card['data']['title'] = 'Dossier DS4 fictif — comparaisons conditionnelles'
    scenario['legal_request']['sector'] = 'construction_metallique'  # hypothèse ; DS2 n'est pas appelé
    doc = card['data']['documents'][0]
    doc.update(document_id='doc-ds4-payslip', file_name='ds4_ahmed_fictif.pdf',
               storage_ref='tradrly://cards/case-ds4-conditional-payroll/documents/doc-ds4-payslip')
    card['data']['evidence'][0]['document_id'] = doc['document_id']
    card['data']['evidence'][0]['citation']['excerpt'] = 'Salaire de base 500,000'
    spec = deepcopy(DOCS[0])
    spec.file_name = doc['file_name']
    spec.title = 'Fiche DS4 distincte — données fictives'
    spec.header = [(left.replace('Agent administratif', 'Ouvrier qualifié'),
                    right.replace('42 h/semaine', '48 h')) for left, right in spec.header]
    spec.rows = [('Salaire de base', '500,000'), ('Prime de transport', '56,000'),
                 ('Prime de présence', '36,000'), ('Salaire brut', '592,000'), ('Retenue CNSS', '54,000')]
    spec.fields.update(base_salary=Value('500,000', '500.000'), gross_salary=Value('592,000', '592.000'),
                       cnss_employee=Value('54,000', '54.000'), work_hours_regime=Value('48 h', '48'),
                       job_qualification=Value('Ouvrier qualifié', 'Ouvrier qualifié'))
    spec.note = 'Scénario synthétique DS4, distinct de la fiche 01. Pas de validation juridique.'
    folder = tmp_path / 'cards' / card['card_id'] / 'documents' / doc['document_id']
    folder.mkdir(parents=True)
    pdf = write_pdf(spec, folder)
    case = golden_case(spec)
    calls = []

    def ds3(request):
        calls.append('ds3')
        answer = _perfect_gemini(case, read_pdf(pdf, document_id=doc['document_id']))
        return handle_request(request, storage_root_dir=tmp_path, client=FakeClient(_output_json(answer)))

    def forbidden(*args, **kwargs):
        pytest.fail('Preparing comparisons must not execute DS2 or DS4')

    flow = CaseIntegrationWorkflow(ds3=ds3, ds2=forbidden, ds4=forbidden)
    actor = UserIdentity('org-demo', 'lawyer-test', 'lawyer', frozenset({card['card_id']}))
    context = ActiveContext('org-demo', card['card_id'], CardType.CASE, {
        'document_id': doc['document_id'], 'document_file_name': doc['file_name'],
        'document_mime_type': doc['mime_type'], 'document_storage_ref': doc['storage_ref']})
    common = {'actor': actor, 'context': context, 'repository': MockCardRepository.from_payload([card])}
    prepared = flow.prepare(**common, subject_id=scenario['subject_id'], evidence_id=scenario['evidence_id'],
                            legal_request=scenario['legal_request'], language='fr')
    raw = flow._sessions[prepared['review_id']]['raw_ds3']
    fields = [name for name, field in raw['result']['fields'].items() if field['value'] is not None and field['citation_id']]
    args = {**common, 'review_id': prepared['review_id'], 'confirmed_fields': fields,
            'confirm_document_link': True, 'parameters': {
                'secteur': annotation('METALLURGIE_BATIMENT'),
                'regime_conventionnel': annotation(42),
                'groupe_transport': annotation(None, 'unknown')},
            'scenarios': [{'scenario_id': name, 'population': annotation(name)} for name in ['admin_tech', 'execution']],
            'prime_selections': [{'index': 0, 'code': 'prime_transport'}, {'index': 1, 'code': 'prime_presence'}],
            'declared_issues': ['Revalorisations SMIG à vérifier', 'Dates et versions des sources à confirmer',
                                'Note et montant de panier à rapprocher du PDF',
                                'Condition de distance de déplacement à vérifier',
                                'PDF de référence et empreinte à confirmer']}
    return flow, args, calls


def test_two_conditional_populations_keep_units_and_original_values(dossier):
    flow, args, calls = dossier
    original = deepcopy(flow._sessions[args['review_id']]['raw_ds3'])
    plan = flow.prepare_payroll_comparisons(**args)
    assert calls == ['ds3']
    assert plan['ds4_handoff']['status'] == 'awaiting_contract_agreement'
    assert plan['document_snapshot']['fields']['base_salary']['value'] == '500.000'
    assert plan['document_snapshot']['fields']['gross_salary']['value'] == '592.000'
    assert plan['document_snapshot']['fields']['cnss_employee']['value'] == '54.000'
    assert plan['document_snapshot']['fields']['work_hours_regime']['value'] == '48'
    for comparison in plan['comparisons']:
        params = comparison['request']['params']
        assert params['regime_heures'] == 48  # jamais remplacé par l'hypothèse 42
        assert params['salaire_base_imprime'] == '500.000'
        assert params['anciennete_annees'] == 6.49589
        assert params['degre'] == '2'
        assert 'groupe' not in params['primes_imprimees'][0]
        assert comparison['parameter_states']['secteur']['status'] == 'hypothesis'
    responses = [accounting(c['request']) for c in plan['comparisons']]
    result = attach_conditional_responses(plan, responses)
    salaries = [next(line for line in c['response']['rapport']['lignes'] if line['rubrique'] == 'salaire_base')
                for c in result['comparisons']]
    assert salaries[0]['montant_convention'] == '641.013'
    assert salaries[0]['unite'] == 'TND/mois'
    assert salaries[1]['montant_convention'] == '3.516'
    assert salaries[1]['unite'] == 'TND/heure'
    assert salaries[1]['motif']['code'] == 'UNITE_DIFFERENTE'
    assert salaries[1]['difference'] is None
    assert result['legal_conclusion'] is None and result['salary_claim'] is None
    assert result['use_as_established_legal_fact'] is False
    assert plan['status'] == 'prepared' and all(c['response'] is None for c in plan['comparisons'])
    assert original == flow._sessions[args['review_id']]['raw_ds3']


def test_missing_document_link_and_foreign_actor_are_blocked(dossier):
    flow, args, _ = dossier
    with pytest.raises(CaseWorkflowError, match='DOCUMENT_LINK'):
        flow.prepare_payroll_comparisons(**{**args, 'confirm_document_link': False})
    actor = args['actor']
    foreign = UserIdentity(actor.organization_id, 'other', actor.role, actor.authorized_card_ids)
    with pytest.raises(CaseWorkflowError, match='CONTEXT_MISMATCH'):
        flow.prepare_payroll_comparisons(**{**args, 'actor': foreign})


@pytest.mark.parametrize('field', ['regime_heures', 'salaire_base_imprime', 'cnss', 'conversion', 'condition_remplie'])
def test_document_overrides_and_extra_calculations_are_not_parameters(dossier, field):
    flow, args, _ = dossier
    with pytest.raises(ValueError):
        flow.prepare_payroll_comparisons(**{**args, 'parameters': {**args['parameters'], field: annotation(42)}})


def test_document_seniority_cannot_be_replaced_by_rounded_hypothesis(dossier):
    flow, args, _ = dossier
    with pytest.raises(ValueError, match='cannot be overridden'):
        flow.prepare_payroll_comparisons(**{**args, 'parameters': {**args['parameters'], 'anciennete_annees': annotation(6.5)}})


def test_unknown_or_weak_fields_cannot_be_confirmed(dossier):
    flow, args, _ = dossier
    raw = flow._sessions[args['review_id']]['raw_ds3']
    raw['result']['fields']['base_salary']['confidence'] = 0.896
    with pytest.raises(ValueError, match='cannot be confirmed'):
        flow.prepare_payroll_comparisons(**args)


def test_wrong_request_response_pair_and_duplicate_are_rejected(dossier):
    flow, args, _ = dossier
    plan = flow.prepare_payroll_comparisons(**args)
    responses = [accounting(c['request']) for c in plan['comparisons']]
    with pytest.raises(ValueError):
        attach_conditional_responses(plan, [responses[0], responses[0]])
    responses[0]['request_id'] = 'foreign'
    with pytest.raises(ValueError, match='does not match'):
        attach_conditional_responses(plan, responses)


def test_official_ds4_request_is_never_enriched_with_calculation_results(dossier):
    flow, args, _ = dossier
    before = deepcopy(flow._sessions[args['review_id']]['request'])
    plan = flow.prepare_payroll_comparisons(**args)
    attach_conditional_responses(plan, [accounting(c['request']) for c in plan['comparisons']])
    assert flow._sessions[args['review_id']]['request'] == before
    assert 'comparisons' not in before and 'legal_conclusion' not in before


@pytest.mark.parametrize('value', [None, {'value': 'METALLURGIE_BATIMENT'}, annotation(None)])
def test_parameters_have_no_implicit_confirmation(dossier, value):
    flow, args, _ = dossier
    with pytest.raises(ValueError):
        flow.prepare_payroll_comparisons(**{**args, 'parameters': {'secteur': value}})


def test_unknown_sector_refusals_are_preserved_without_a_fallback_population(dossier):
    flow, args, _ = dossier
    plan = flow.prepare_payroll_comparisons(**{**args, 'parameters': {'secteur': annotation('UNKNOWN')}})
    responses = [accounting(c['request']) for c in plan['comparisons']]
    assert all(r['status'] == 'refus' for r in responses)
    result = attach_conditional_responses(plan, responses)
    assert all(c['response']['rapport'] is None for c in result['comparisons'])
    assert result['legal_conclusion'] is None


def test_caller_cannot_promote_the_bundle_to_a_legal_conclusion(dossier):
    flow, args, _ = dossier
    plan = flow.prepare_payroll_comparisons(**args)
    responses = [accounting(c['request']) for c in plan['comparisons']]
    plan['legal_conclusion'] = 'conforme'
    with pytest.raises(ValueError, match='legal conclusions'):
        attach_conditional_responses(plan, responses)


@pytest.mark.parametrize('field,value', [('request_id', 'foreign'), ('card_id', 'other-case'),
                                        ('document_id', 'other-document'), ('case_id', 'other-case'), ('mode', 'mock')])
def test_stored_ds3_provenance_is_rechecked(dossier, field, value):
    flow, args, _ = dossier
    flow._sessions[args['review_id']]['raw_ds3'][field] = value
    with pytest.raises(ValueError, match='Live DS3 response'):
        flow.prepare_payroll_comparisons(**args)


@pytest.mark.parametrize('selection', [[], [{'index': 0, 'code': 'prime_transport'}]])
def test_incomplete_prime_list_is_never_reported_as_absent(dossier, selection):
    flow, args, _ = dossier
    with pytest.raises(ValueError, match='INCOMPLETE_PRIME_MAPPING'):
        flow.prepare_payroll_comparisons(**{**args, 'prime_selections': selection})


def test_omitted_unreadable_prime_blocks_report(dossier):
    flow, args, _ = dossier
    flow._sessions[args['review_id']]['raw_ds3']['result']['pay_lines'][1]['confidence'] = 0.42
    with pytest.raises(ValueError, match='UNREADABLE_PRIME_LINES'):
        flow.prepare_payroll_comparisons(**{**args, 'prime_selections': []})


@pytest.mark.parametrize('change', ['different_subject', 'unconfirmed_name'])
def test_document_identity_must_match_confirmed_case_subject(dossier, change):
    flow, args, _ = dossier
    if change == 'different_subject':
        flow._sessions[args['review_id']]['public']['subject_name'] = 'Karim Haddad'
    else:
        args['confirmed_fields'].remove('employee_name')
    with pytest.raises(ValueError, match='DOCUMENT_SUBJECT_IDENTITY_MISMATCH'):
        flow.prepare_payroll_comparisons(**args)


def test_ds4_handoff_preserves_pairs_and_minimizes_context(dossier):
    from src.orchestrator.conditional_payroll import build_conditional_ds4_handoff
    flow, args, _ = dossier
    plan = flow.prepare_payroll_comparisons(**args)
    bundle = attach_conditional_responses(plan, [accounting(c['request']) for c in plan['comparisons']])
    before = deepcopy(bundle)
    handoff = build_conditional_ds4_handoff(bundle)
    context = handoff['conditional_payroll_context']
    for exchange, comparison, scenario in zip(handoff['ds5_exchanges'], bundle['comparisons'], context['scenarios']):
        assert exchange == {'case_id': bundle['case_id'], 'request': comparison['request'], 'response': comparison['response']}
        assert scenario['parameter_states'] == comparison['parameter_states']
    assert context['association_status'] == 'caller_declared'
    assert context['evaluation_status'] == 'pending_verification'
    assert context['backend_document_association_verified'] is False
    assert not {'document_snapshot', 'document_parameters', 'document_citations', 'confirmed_document_fields'} & context.keys()
    assert all(set(c) == {'citation_id', 'document_id', 'page'} for c in context['documentary_provenance'])
    assert bundle == before
    handoff['ds5_exchanges'][0]['request']['params']['secteur'] = 'changed'
    assert bundle == before


@pytest.mark.parametrize('language', ['fr', 'ar'])
def test_presentation_adds_prudence_without_changing_official_report_or_degree(dossier, language):
    from src.orchestrator.conditional_payroll import build_conditional_ds4_handoff, build_conditional_report_presentation
    flow, args, _ = dossier
    plan = flow.prepare_payroll_comparisons(**args)
    responses = [accounting(c['request']) for c in plan['comparisons']]
    originals = deepcopy(responses)
    bundle = attach_conditional_responses(plan, responses)
    handoff = build_conditional_ds4_handoff(bundle)
    for comparison, scenario, exchange, original in zip(bundle['comparisons'], handoff['conditional_payroll_context']['scenarios'], handoff['ds5_exchanges'], originals):
        text = build_conditional_report_presentation(comparison, language=language)
        assert text.endswith(original['texte_' + language])
        assert exchange['response'] == original == comparison['response']
        assert {r['code'] for r in scenario['report_reservations']} == {
            'GRID_APPLICABILITY_UNVERIFIED', 'SMIG_SUBSEQUENT_REVALUATIONS_UNVERIFIED'}
        for note in scenario['report_reservations']:
            assert note['status'] == 'pending_verification'
            assert note['message_' + language] in text
        salary = next(line for line in exchange['response']['rapport']['lignes'] if line['rubrique'] == 'salaire_base')
        assert salary['observation']['degre_imprime'] == '2'
        assert salary['observation']['degre_deduit'] == '4'
        assert salary['observation']['message_' + language] in text
    assert responses == originals


@pytest.mark.parametrize('transport,amount', [(False, '0.560'), (True, '0.160')])
@pytest.mark.parametrize('language', ['fr', 'ar'])
def test_real_ds5_panier_contradiction_and_unknown_date_survive_handoff(dossier, transport, amount, language):
    """Test aval sur échanges DS5 ; ne revendique pas une nouvelle extraction PDF."""
    from src.orchestrator.conditional_payroll import build_conditional_ds4_handoff, build_conditional_report_presentation
    flow, args, _ = dossier
    plan = flow.prepare_payroll_comparisons(**args)
    # Entrées contrôlées pour qualifier le transport des réserves DS5.
    for comparison in plan['comparisons']:
        comparison['request']['params']['primes_imprimees'] = [
            {'code': 'prime_panier_qefa', 'montant': '0.560', 'transport_assure': transport}]
    responses = [accounting(c['request']) for c in plan['comparisons']]
    bundle = attach_conditional_responses(plan, responses)
    handoff = build_conditional_ds4_handoff(bundle)
    for comparison, exchange in zip(bundle['comparisons'], handoff['ds5_exchanges']):
        assert exchange['response'] == comparison['response']
        line = next(l for l in exchange['response']['rapport']['lignes'] if l['code'] == 'prime_panier_qefa')
        assert line['montant_convention'] == amount and line['unite'] == 'TND/jour'
        hypotheses = line['hypotheses_' + language]
        assert len(hypotheses) >= 2
        assert line['citations'][0]['page'] == 16
        presentation = build_conditional_report_presentation(comparison, language=language)
        assert all(h in presentation for h in hypotheses)
        assert bundle['legal_conclusion'] is None and bundle['salary_claim'] is None


def test_refusal_is_not_presented_as_a_grid_comparison(dossier):
    from src.orchestrator.conditional_payroll import build_conditional_report_presentation
    flow, args, _ = dossier
    plan = flow.prepare_payroll_comparisons(**{**args, 'parameters': {'secteur': annotation('UNKNOWN')}})
    bundle = attach_conditional_responses(plan, [accounting(c['request']) for c in plan['comparisons']])
    for comparison in bundle['comparisons']:
        assert comparison['report_reservations'] == []
        assert build_conditional_report_presentation(comparison, language='fr') == comparison['response']['refus']['message_fr']


def test_real_displacement_conditions_and_unknown_date_are_not_lost(dossier):
    from src.orchestrator.conditional_payroll import build_conditional_report_presentation
    flow, args, _ = dossier
    plan = flow.prepare_payroll_comparisons(**args)
    for comparison in plan['comparisons']:
        comparison['request']['params']['primes_imprimees'] = [
            {'code': 'prime_deplacement_chantier', 'montant': '0.750'}]
    bundle = attach_conditional_responses(plan, [accounting(c['request']) for c in plan['comparisons']])
    for comparison in bundle['comparisons']:
        line = next(l for l in comparison['response']['rapport']['lignes'] if l['code'] == 'prime_deplacement_chantier')
        for language in ('fr', 'ar'):
            text = build_conditional_report_presentation(comparison, language=language)
            assert line['hypotheses_' + language]
            assert all(h in text for h in line['hypotheses_' + language])
        assert '40 km au plus' in comparison['response']['texte_fr']
        assert line['statut'] == 'non_verifiable'
        assert line['motif']['code'] == 'CONDITION_NON_VERIFIABLE'


@pytest.mark.parametrize('status,value,origin', [
    ('unknown', None, 'utilisateur'), ('hypothesis', 'cadres', 'utilisateur'),
    ('confirmed', 'cadres', 'utilisateur'), ('confirmed', 'cadres', 'carte'),
])
def test_declared_transport_group_is_context_only_for_both_populations(dossier, status, value, origin):
    from src.orchestrator.conditional_payroll import build_conditional_ds4_handoff, build_conditional_report_presentation
    flow, args, _ = dossier
    group = {**annotation(value, status), 'origin': origin,
             'reference': 'Déclaration de classification, même si sa référence ressemble à une source vérifiée'}
    plan = flow.prepare_payroll_comparisons(**{**args, 'parameters': {**args['parameters'], 'groupe_transport': group}})
    requests = deepcopy([c['request'] for c in plan['comparisons']])
    assert [r['params']['population'] for r in requests] == ['admin_tech', 'execution']
    assert all('groupe' not in prime for r in requests for prime in r['params']['primes_imprimees'])
    responses = [accounting(r) for r in requests]
    originals = deepcopy(responses)
    bundle = attach_conditional_responses(plan, responses)
    handoff = build_conditional_ds4_handoff(bundle)
    for comparison, exchange, scenario in zip(bundle['comparisons'], handoff['ds5_exchanges'], handoff['conditional_payroll_context']['scenarios']):
        assert scenario['parameter_states']['groupe_transport'] == group
        assert scenario['parameter_assessments']['groupe_transport']['transmitted_to_ds5'] is False
        line = next(l for l in exchange['response']['rapport']['lignes'] if l['code'] == 'prime_transport')
        assert line['statut'] == 'non_verifiable'
        assert line['motif']['code'] == 'GROUPE_NON_LU'
        assert line['difference'] is None and line['montant_convention'] is None
        assert 'attestation_classification' in line['documents']
        for lang in ('fr', 'ar'):
            text = build_conditional_report_presentation(comparison, language=lang)
            assert text.endswith(exchange['response']['texte_' + lang])
            assert line['motif']['message_' + lang] in text
    assert responses == originals
    assert [e['request'] for e in handoff['ds5_exchanges']] == requests
    assert [e['response'] for e in handoff['ds5_exchanges']] == originals


def test_prepared_legacy_group_injection_is_rejected_instead_of_relabelled(dossier):
    flow, args, _ = dossier
    plan = flow.prepare_payroll_comparisons(**args)
    for c in plan['comparisons']:
        c['request']['params']['primes_imprimees'][0]['groupe'] = 'cadres'
    responses = [accounting(c['request']) for c in plan['comparisons']]
    assert all(next(l for l in r['rapport']['lignes'] if l['code'] == 'prime_transport')['difference'] == '-44.533'
               for r in responses)
    with pytest.raises(ValueError, match='independently verified provenance'):
        attach_conditional_responses(plan, responses)


@pytest.mark.parametrize('change', ['context_missing', 'exchanges_missing', 'request_mismatch', 'case_mismatch',
                                  'missing_scenario', 'promoted_confirmation', 'joint_flag_missing'])
def test_joint_handoff_refuses_separation_and_mismatched_context(dossier, change):
    from src.orchestrator.conditional_payroll import build_conditional_ds4_handoff
    from src.orchestrator.conditional_payroll_handoff import validate_conditional_ds4_handoff
    flow, args, _ = dossier
    plan = flow.prepare_payroll_comparisons(**args)
    handoff = build_conditional_ds4_handoff(attach_conditional_responses(plan, [accounting(c['request']) for c in plan['comparisons']]))
    if change == 'context_missing':
        del handoff['conditional_payroll_context']
    elif change == 'exchanges_missing':
        del handoff['ds5_exchanges']
    else:
        context = handoff['conditional_payroll_context']
        if change == 'request_mismatch':
            context['scenarios'][0]['request_id'] = 'another-exchange'
        elif change == 'case_mismatch':
            context['case_id'] = 'another-case'
        elif change == 'missing_scenario':
            context['scenarios'].pop()
        elif change == 'promoted_confirmation':
            context['backend_document_association_verified'] = True
        else:
            del context['requires_joint_consumption']
    with pytest.raises(ValueError):
        validate_conditional_ds4_handoff(handoff)


def test_consumer_must_accept_context_and_exchanges_together(dossier):
    from src.orchestrator.conditional_payroll import build_conditional_ds4_handoff
    from src.orchestrator.conditional_payroll_handoff import consume_conditional_ds4_handoff
    flow, args, _ = dossier
    plan = flow.prepare_payroll_comparisons(**args)
    handoff = build_conditional_ds4_handoff(attach_conditional_responses(plan, [accounting(c['request']) for c in plan['comparisons']]))
    original = deepcopy(handoff)
    received = []

    def joint_consumer(*, ds5_exchanges, conditional_payroll_context):
        received.append({'ds5_exchanges': ds5_exchanges, 'conditional_payroll_context': conditional_payroll_context})
        return 'context_and_exchanges_received'

    assert consume_conditional_ds4_handoff(handoff, consumer=joint_consumer) == 'context_and_exchanges_received'
    assert received == [original]
    received[0]['conditional_payroll_context']['case_id'] = 'consumer mutation'
    assert handoff == original

    def exchanges_only(*, ds5_exchanges):
        pytest.fail('An exchanges-only consumer must never be invoked for this flow')

    with pytest.raises(ValueError, match='together'):
        consume_conditional_ds4_handoff(handoff, consumer=exchanges_only)
