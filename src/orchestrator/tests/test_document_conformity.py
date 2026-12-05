"""DS1 → lecture DS3 réelle locale (Gemini simulé) → revue → rapport DS5 réel."""

from copy import deepcopy
import pytest

from src.orchestrator import web_app as web
from src.orchestrator.audit import AuditTrail
from src.orchestrator.document_intelligence_adapter import DocumentIntelligenceAdapter
from src.orchestrator.hybrid_dispatcher import HybridSpecialistDispatcher
from src.document_intelligence.service import handle_request
from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR
from src.document_intelligence.tests.test_document_intelligence_gemini import _perfect_client
from src.orchestrator.track_b_adapter import TrackBAdapter


@pytest.fixture
def document_review(tmp_path, monkeypatch):
    monkeypatch.setattr(web, '_DOCUMENT_REVIEWS', {})
    monkeypatch.setattr(web, '_WEB_AUDIT', AuditTrail())

    def prepare(case='DS3-01', document_id='doc-company-payslip-01', confirm=True, transform=None, message='Analyse ce document PDF'):
        def handler(request):
            doc = request['document']
            folder = tmp_path / 'cards' / request['context']['card_id'] / 'documents' / doc['document_id']
            folder.mkdir(parents=True, exist_ok=True)
            (folder / doc['file_name']).write_bytes((DOCS_DIR / doc['file_name']).read_bytes())
            response = handle_request(request, storage_root_dir=tmp_path, client=_perfect_client(case))
            if transform:
                transform(response)
            return response

        result = web.chat({'message': message, 'language': 'fr',
                           'card_id': 'company-demo-001', 'document_id': document_id},
                          dispatcher=HybridSpecialistDispatcher(document_intelligence_adapter=DocumentIntelligenceAdapter(handler, handler_mode='live')))
        review = result['document_review']
        assert review
        if confirm:
            response = web.confirm_document_review({'review_id': review['review_id'],
                'confirmed_fields': [f['name'] for f in review['fields'] if f['state'] == 'verified']})
            assert response['status'] == 'confirmed'
        return review['review_id']
    return prepare


def report(review_id, **extra):
    primes = [{'index': index, 'code': code} for index, code in enumerate(
        ['prime_transport', 'prime_presence'][:len(web._DOCUMENT_REVIEWS[review_id]['pay_lines'])])]
    return web.report_from_document_review({'review_id': review_id, 'language': 'fr',
        'user_inputs': {'employee_id': 'employee-demo-01', 'primes': primes, **extra}})


def test_fiche01_report_preserves_exact_salary_and_seniority(document_review):
    review_id = document_review()
    legacy = web.calculate_from_document_review({'review_id': review_id, 'operation': 'salaire_base', 'language': 'fr',
                                                 'user_inputs': {'population': 'admin_tech', 'anciennete_annees': '6.49589'}})
    assert legacy['result']['montant'] == '641.013'
    assert legacy['salary_comparison_warning'] is None
    response = report(review_id, primes=[{'index': 0, 'code': 'prime_transport'}, {'index': 1, 'code': 'prime_presence'}])
    assert response['status'] == 'success', response
    result = response['rapport']
    salary = next(line for line in result['lignes'] if line['rubrique'] == 'salaire_base')
    assert salary['montant_convention'] == '641.013'
    assert salary['montant_imprime'] == '641.013'
    assert salary['statut'] == 'conforme'
    assert result['fiche']['anciennete_annees'] == 6.49589
    assert result['fiche']['degre'] == '2'
    assert result['origines']['population'] == 'carte'
    assert result['origines']['secteur'] == 'carte'
    assert result['aucune_ligne_verifiee'] is False
    assert response['texte_fr'] and response['texte_ar']
    assert any(c['page'] == 34 for c in response['citations'])
    assert any(line.get('motif', {}).get('code') == 'GROUPE_NON_LU' for line in result['lignes'] if line.get('motif'))
    # D43 : DS3 renvoie le 42 h/semaine imprimé ; plus de régime manquant sur la fiche 01.
    assert result['fiche']['regime_heures'] == 42
    assert not any(c['champ'] == 'regime_heures' for c in result['champs_manquants'])


def test_fiche02_nulls_are_preserved_and_incomplete_report_is_blocked(document_review,monkeypatch):
    review_id=document_review('DS3-04','doc-company-payslip-02')
    review=web._DOCUMENT_REVIEWS[review_id]
    assert review['fields']['hire_date']['value'] is None
    assert review['fields']['work_hours_regime']['value'] is None
    assert review['fields']['category']['value']=='2B'
    monkeypatch.setattr(web,'TrackBAdapter',lambda:pytest.fail('Incomplete reading must not reach DS5'))
    response=report(review_id,employee_id='',population='execution')
    assert response['code']=='INCOMPLETE_DS3_READING' and response['rapport'] is None


@pytest.mark.parametrize('field', ['request_id', 'card_id', 'document_id'])
def test_wrong_ds3_provenance_never_reaches_the_report(document_review, field):
    review_id = document_review(transform=lambda response: response.update({field: 'foreign'}))
    assert report(review_id)['code'] == 'LIVE_PROVENANCE_REQUIRED'


@pytest.mark.parametrize('confirmed', [False, True])
def test_no_report_before_confirmation_or_from_mock(document_review, monkeypatch, confirmed):
    review_id = document_review(confirm=confirmed)
    if confirmed:
        web._DOCUMENT_REVIEWS[review_id]['mode'] = 'mock'
    monkeypatch.setattr(web, 'TrackBAdapter', lambda: pytest.fail('DS5 must not run'))
    assert report(review_id)['code'] == ('NON_LIVE_DOCUMENT' if confirmed else 'CONFIRMATION_REQUIRED')


@pytest.mark.parametrize('extra', [
    {'secteur': 'TEXTILE'}, {'date': '2001-01-01'}, {'salaire_base_imprime': '999.000'},
    {'documents_fournis': ['attestation_classification']},
    {'primes': [{'index': 0, 'code': 'prime_transport', 'montant': '999.000'}]},
    {'primes': [{'index': 0, 'code': 'prime_transport', 'condition_remplie': True}]},
    {'employee_id': 'other-card-employee'},
    {'employee_id': False}, {'population': []},
])
def test_client_cannot_override_document_card_or_conditions(document_review, extra):
    assert report(document_review(), **extra)['code'] == 'INVALID_REPORT_INPUT'


def test_foreign_actor_cannot_use_review(document_review, monkeypatch):
    from src.orchestrator.models import UserIdentity
    review_id = document_review()
    actor = web._demo_actor()
    monkeypatch.setattr(web, '_demo_actor', lambda: UserIdentity(actor.organization_id, 'other-user', actor.role, actor.authorized_card_ids))
    assert report(review_id)['code'] == 'ACCESS_DENIED'
    assert web.confirm_document_review({'review_id': review_id, 'confirmed_fields': []})['error'] == 'review_not_authorized'


def test_unverified_fields_and_foreign_citations_never_reach_report(document_review):
    from src.orchestrator.document_conformity import build_report_params
    review_id = document_review()
    review = deepcopy(web._DOCUMENT_REVIEWS[review_id])
    review['pay_lines'] = []  # Isolate field filtering; prime completeness is tested separately.
    review['fields']['base_salary']['confidence'] = 0.896
    params = build_report_params(review, {'track_b_defaults': {'secteur': 'METALLURGIE_BATIMENT'}}, {}, ['fiche_de_paie'])
    assert 'salaire_base_imprime' not in params
    for citation in review['citations']:
        citation['document_id'] = 'foreign-document'
    params = build_report_params(review, {'track_b_defaults': {'secteur': 'METALLURGIE_BATIMENT'}}, {}, ['fiche_de_paie'])
    assert 'categorie' not in params
    assert params['anciennete_annees'] is None


@pytest.mark.parametrize('indices', [[0, 0], [True], [-1], [999]])
def test_prime_indices_are_bound_to_the_review(document_review, indices):
    response = report(document_review(), primes=[{'index': index, 'code': 'prime_transport'} for index in indices])
    assert response['code'] == 'INVALID_REPORT_INPUT'


def test_declared_population_has_user_origin(document_review):
    response = report(document_review(), population='execution')
    assert response['status'] == 'success'
    assert response['rapport']['origines']['population'] == 'utilisateur'


@pytest.mark.parametrize('verified,foreign,expected', [(True, False, True), (False, False, False), (True, True, False)])
def test_other_documents_must_be_verified_and_scoped(document_review, verified, foreign, expected):
    review_id = document_review()
    other = deepcopy(web._DOCUMENT_REVIEWS[review_id])
    other.update(document_id='doc-company-wage-grid-01', document_type='contrat_travail', source_verified=verified)
    if foreign:
        other['user_id'] = 'someone-else'
    web._DOCUMENT_REVIEWS['other'] = other
    response = report(review_id)
    assert response['status'] == 'success'
    assert ('contrat_de_travail' in response['rapport']['documents_fournis']) is expected


@pytest.mark.parametrize('status', ['refus', 'erreur'])
def test_report_refusal_and_error_keep_bilingual_messages(status):
    request = {'contract_version': 'track_b.v1', 'request_id': 'bad-sector', 'operation': 'rapport_conformite',
               'lang': 'fr', 'params': {'secteur': 'UNKNOWN'}}
    from src.track_b_accounting.contract.handler import handle
    response = handle(request)
    if status == 'erreur':
        response.update(status='erreur', refus=None,
                        erreur={'type': 'INTERNE', 'message_fr': 'Incident.', 'message_ar': 'خطا.'})
    result = TrackBAdapter(lambda _: response)({'agent': 'track_b_accounting', 'operation': 'compute',
                                               'request_id': request['request_id'], 'params': {'track_b_request': request}})
    assert result['status'] == ('error' if status == 'erreur' else 'refused')
    assert result['error']['message_fr'] and result['error']['message_ar']
    assert result['data'] is None and result['citations'] == []


def test_low_confidence_and_missing_prime_cannot_be_sent(document_review):
    review_id = document_review()
    review = web._DOCUMENT_REVIEWS[review_id]
    for value in (0.896, 0.89999):
        review['pay_lines'][0]['confidence'] = value
        assert report(review_id, primes=[{'index': 0, 'code': 'prime_transport'}])['code'] == 'UNREADABLE_PRIME_LINES'
    review['pay_lines'][0]['confidence'] = 1.0
    review['pay_lines'][0]['amount'] = None
    assert report(review_id, primes=[{'index': 0, 'code': 'prime_transport'}])['code'] == 'UNREADABLE_PRIME_LINES'


def test_empty_citations_are_valid_when_nothing_is_verifiable():
    request = {'contract_version': 'track_b.v1', 'request_id': 'empty-report', 'operation': 'rapport_conformite',
               'lang': 'fr', 'params': {'secteur': 'METALLURGIE_BATIMENT'}}
    result = TrackBAdapter()({'agent': 'track_b_accounting', 'operation': 'compute', 'request_id': 'empty-report',
                              'params': {'track_b_request': request}})
    assert result['status'] == 'success'
    assert result['data']['rapport']['aucune_ligne_verifiee'] is True
    assert result['citations'] == []


def test_partial_report_without_confirmed_amount_still_reaches_ui(document_review):
    review_id = document_review(confirm=False)
    confirmed = web.confirm_document_review({'review_id': review_id, 'confirmed_fields': []})
    assert confirmed['status'] == 'confirmed'
    response = report(review_id, employee_id='')
    assert response['status'] == 'success'
    assert response['rapport']['aucune_ligne_verifiee'] is True
    assert response['citations'] == []
    assert response['texte_fr'] and response['texte_ar']


def test_wrong_response_identity_is_not_displayed():
    from src.track_b_accounting.contract.handler import handle
    from src.orchestrator.tool_contracts import ToolContractError
    request = {'contract_version': 'track_b.v1', 'request_id': 'correct-id', 'operation': 'rapport_conformite',
               'lang': 'fr', 'params': {'secteur': 'METALLURGIE_BATIMENT'}}
    response = handle(request)
    response['request_id'] = 'other-request'
    with pytest.raises(ToolContractError, match='Invalid Track B report response'):
        TrackBAdapter(lambda _: response)({'agent': 'track_b_accounting', 'operation': 'compute', 'request_id': 'correct-id',
                                          'params': {'track_b_request': request}})


def test_report_is_accessible_through_http_api(document_review):
    from http.server import ThreadingHTTPServer
    from threading import Thread
    import json
    import urllib.request

    review_id = document_review()
    server = ThreadingHTTPServer(('127.0.0.1', 0), web.AppHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f'http://127.0.0.1:{server.server_port}/api/document-reviews/report',
            data=json.dumps({'review_id': review_id, 'language': 'ar',
                             'user_inputs': {'employee_id': 'employee-demo-01', 'primes': [
                                 {'index': 0, 'code': 'prime_transport'}, {'index': 1, 'code': 'prime_presence'}]}}).encode(),
            headers={'Content-Type': 'application/json'}, method='POST')
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.load(response)
        assert payload['status'] == 'success'
        assert payload['texte_ar']
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_audit_contains_no_amounts_or_document_payload(document_review):
    report(document_review())
    details = web._WEB_AUDIT.events()[-1].details
    assert details['domain_operation'] == 'rapport_conformite'
    assert set(details) == {'agent', 'operation', 'domain_operation', 'final_state'}


@pytest.mark.parametrize('value,expected', [('120', 120), ('10', 10), ('nan', 30), ('-1', 30), ('999', 30), ('bad', 30)])
def test_live_timeout_is_bounded_server_configuration(monkeypatch, value, expected):
    monkeypatch.setenv('DS1_TOOL_TIMEOUT_SECONDS', value)
    assert web._chat_execution_limits().tool_timeout_seconds == expected


@pytest.mark.parametrize('primes', [[], [{'index': 0, 'code': 'prime_transport'}]])
def test_no_partial_prime_list_reaches_track_b(document_review, monkeypatch, primes):
    review_id = document_review()
    monkeypatch.setattr(web, 'TrackBAdapter', lambda: pytest.fail('Incomplete prime list must not reach DS5'))
    response = report(review_id, primes=primes)
    assert response['code'] == 'INCOMPLETE_PRIME_MAPPING'
    assert response['rapport'] is None
    assert response['message_fr'] and response['message_ar']


@pytest.mark.parametrize('change', [{'amount': None}, {'confidence': 0.896}, {'citation_id': 'missing'}])
def test_unselected_unreadable_prime_still_blocks_entire_report(document_review, monkeypatch, change):
    review_id = document_review()
    web._DOCUMENT_REVIEWS[review_id]['pay_lines'][1].update(change)
    monkeypatch.setattr(web, 'TrackBAdapter', lambda: pytest.fail('Unreadable prime must not reach DS5'))
    response = report(review_id, primes=[{'index': 0, 'code': 'prime_transport'}])
    assert response['code'] == 'UNREADABLE_PRIME_LINES'
    assert response['rapport'] is None


def test_fiche02_rejects_ahmed_profile_even_with_population_override(document_review, monkeypatch):
    review_id = document_review('DS3-04', 'doc-company-payslip-02')
    monkeypatch.setattr(web, 'TrackBAdapter', lambda: pytest.fail('Foreign employee profile must not reach DS5'))
    assert report(review_id)['code'] == 'EMPLOYEE_NAME_MISMATCH'
    assert report(review_id, population='execution')['code'] == 'EMPLOYEE_NAME_MISMATCH'


@pytest.mark.parametrize('mutation', ['unconfirmed', 'null', 'low_confidence', 'short_name'])
def test_profile_requires_full_usable_confirmed_document_name(document_review, monkeypatch, mutation):
    review_id = document_review()
    review = web._DOCUMENT_REVIEWS[review_id]
    if mutation == 'unconfirmed':
        review['confirmed_fields'].discard('employee_name')
    elif mutation == 'null':
        review['fields']['employee_name']['value'] = None
    elif mutation == 'low_confidence':
        review['fields']['employee_name']['confidence'] = 0.896
    else:
        review['fields']['employee_name']['value'] = 'Ahmed'
    monkeypatch.setattr(web, 'TrackBAdapter', lambda: pytest.fail('Unmatched identity must not reach DS5'))
    assert report(review_id)['code'] == 'EMPLOYEE_NAME_MISMATCH'


def test_report_options_only_offer_matching_confirmed_employee(document_review):
    first = document_review()
    review = web._DOCUMENT_REVIEWS[first]
    confirmed = web.confirm_document_review({'review_id': first, 'confirmed_fields': list(review['confirmed_fields'])})
    assert confirmed['rapport_options']['employees'] == [
        {'employee_id': 'employee-demo-01', 'label': 'Ahmed Ben Salah'}]
    second = document_review('DS3-04', 'doc-company-payslip-02')
    review = web._DOCUMENT_REVIEWS[second]
    confirmed = web.confirm_document_review({'review_id': second, 'confirmed_fields': list(review['confirmed_fields'])})
    assert confirmed['rapport_options']['employees'] == []


def test_name_matching_only_normalizes_spacing_and_case(document_review):
    review_id = document_review()
    web._DOCUMENT_REVIEWS[review_id]['fields']['employee_name']['value'] = '  AHMED  BEN SALAH '
    response = report(review_id)
    assert response['status'] == 'success'
    assert response['rapport']['origines']['population'] == 'carte'


def test_unmatched_employee_incomplete_reading_is_not_replaced_by_profile(document_review):
    review_id=document_review('DS3-04','doc-company-payslip-02')
    response=report(review_id,employee_id='',population='execution')
    assert response['code']=='INCOMPLETE_DS3_READING'
    assert web._DOCUMENT_REVIEWS[review_id]['fields']['hire_date']['value'] is None



@pytest.mark.parametrize('visible_prime',[True,False])
def test_discarded_prime_and_incomplete_ds3_block_legacy_report(document_review,monkeypatch,visible_prime):
    warning='pay_lines : libellé « Prime de rendement » absent de la ligne p1_l9, ignoré.'
    def incomplete(response):
        response['result']['complete']=False
        response['result']['pay_lines']=response['result']['pay_lines'][:1] if visible_prime else []
        response['warnings'].append(warning)
    review_id=document_review(transform=incomplete)
    review=web._DOCUMENT_REVIEWS[review_id]
    assert review['complete'] is False and warning in review['warnings']
    options=web.confirm_document_review({'review_id':review_id,'confirmed_fields':list(review['confirmed_fields'])})['rapport_options']
    assert options['complete'] is False
    monkeypatch.setattr(web,'TrackBAdapter',lambda:pytest.fail('Incomplete DS3 reading must not reach DS5'))
    result=report(review_id)
    assert result['code']=='INCOMPLETE_DS3_READING'
    assert result['rapport'] is None and result['citations']==[]
    assert warning in review['warnings']


@pytest.mark.parametrize('complete',[None,False,1,'true','missing'])
def test_legacy_mapper_requires_explicit_complete_true(document_review,complete):
    from src.orchestrator.document_conformity import build_report_params,ReportInputError
    review_id=document_review()
    review=deepcopy(web._DOCUMENT_REVIEWS[review_id])
    if complete=='missing':review.pop('complete')
    else:review['complete']=complete
    with pytest.raises(ReportInputError,match='INCOMPLETE_DS3_READING'):
        build_report_params(review,{'track_b_defaults':{'secteur':'METALLURGIE_BATIMENT'}},{},['fiche_de_paie'])


@pytest.mark.parametrize('question',['Analyse cette fiche de paie','Quel est le salaire de base sur cette fiche de paie ?'])
def test_natural_payslip_question_reaches_actual_ds3_route(document_review,question):
    review_id=document_review(message=question)
    assert web._DOCUMENT_REVIEWS[review_id]['document_type']=='fiche_de_paie'
