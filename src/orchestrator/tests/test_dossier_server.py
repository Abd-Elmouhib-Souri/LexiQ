"""Composition DS1 serveur, avec services de confiance simulés explicitement."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.orchestrator.dossier_server import DossierServerRuntime
from src.orchestrator.strict_ds4_backend import BackendTrustError
from src.orchestrator.tests.test_dossier_analysis import case, response
from src.orchestrator.tests.test_dossier_document_context import builder, reports


@pytest.fixture
def runtime(case):
    state = {'session': case['session'], 'active': True, 'allowed': True, 'calls': []}
    def authorize(**kwargs):
        state['calls'].append(kwargs)
        return state['allowed']
    def backend(**kwargs):
        state['snapshot'] = deepcopy(kwargs['snapshot'])
        return SimpleNamespace(run=lambda **unused: reports(case))
    state['config'] = dict(resolve_session=lambda transport: state['session'],
        verify_session=lambda session: state['active'], load_cards=lambda **unused: case['cards'],
        authorize=authorize, strict_backend=backend, contract_context_builder=builder,
        load_document_pair=lambda **unused: {'contract_document_id':'contract','payslip_document_id':'pay'},
        ds3=response, clock=lambda:case['now'][0])
    state['runtime'] = DossierServerRuntime(**state['config'])
    return state


def read_and_confirm(runtime, case):
    server = runtime['runtime']
    for doc in ['pay','contract']:
        review = server.handle('extract', {'dossier_id':case['dossier'], 'document_id':doc,
            'language':'fr'}, transport=object())['review']
        server.handle('confirm', {'dossier_id':case['dossier'], 'document_id':doc,
            'review_id':review['review_id'], 'confirmed_fields':['employee_name','base_salary'],
            'confirm_document_link':True}, transport=object())


def test_composed_services_keep_server_snapshot_and_separate_context(runtime, case):
    read_and_confirm(runtime, case)
    result = runtime['runtime'].handle('analyze', {'dossier_id':case['dossier']}, transport=object())
    assert result['status'] == 'complete'
    snap = runtime['snapshot']
    assert snap['session_id'] == case['session'].session_id
    assert {d['document_id'] for d in snap['documents']} == {'contract','pay'}
    assert snap['documentary_context']['scope'] == 'documentary_context_only'
    assert all(d['review_trust']=='authenticated_session' for d in snap['documents'])
    assert all(call['case_id']==case['dossier'] for call in runtime['calls'])
    assert result['legal_conclusion'] is None and result['lawyer_validated'] is False


@pytest.mark.parametrize('defect', ['missing','expired','revoked','denied'])
def test_session_and_access_fail_before_ds3(runtime, case, defect):
    calls=[]
    runtime['runtime'].workflow.ds3=lambda req:calls.append(req)
    if defect=='missing': runtime['session']=None
    if defect=='expired': runtime['session']=replace(case['session'], expires_at=99)
    if defect=='revoked': runtime['active']=False
    if defect=='denied': runtime['allowed']=False
    with pytest.raises(BackendTrustError):
        runtime['runtime'].handle('extract', {'dossier_id':case['dossier'], 'document_id':'pay',
            'language':'fr'}, transport=object())
    assert not calls


def test_no_local_review_promoted_when_session_changes(runtime, case):
    read_and_confirm(runtime, case)
    runtime['session']=replace(case['session'], session_id='different-session')
    result=runtime['runtime'].handle('analyze', {'dossier_id':case['dossier']}, transport=object())
    assert result['status']=='blocked' and 'snapshot' not in runtime


@pytest.mark.parametrize('defect', ['revoked','denied','expiry','reference'])
def test_changes_during_backend_block_restitution(runtime, case, defect):
    def backend(**kwargs):
        def run(**unused):
            if defect=='revoked': runtime['active']=False
            if defect=='denied': runtime['allowed']=False
            if defect=='expiry': case['now'][0]=2000
            if defect=='reference': case['cards'][0]['data']['documents'][0]['storage_ref']='changed'
            return reports(case)
        return SimpleNamespace(run=run)
    runtime['runtime'].workflow.strict_backend=backend
    read_and_confirm(runtime, case)
    with pytest.raises(BackendTrustError):
        runtime['runtime'].handle('analyze', {'dossier_id':case['dossier']}, transport=object())


def test_server_dependencies_cannot_be_partial(runtime):
    with pytest.raises(BackendTrustError):
        DossierServerRuntime(**{**runtime['config'], 'authorize':None})


def test_http_configuration_rejects_untyped_provider(monkeypatch):
    from src.orchestrator import web_app
    original=web_app._DOSSIER_SERVER_RUNTIME
    with pytest.raises(BackendTrustError): web_app.configure_dossier_server(object())
    assert web_app._DOSSIER_SERVER_RUNTIME is original


def test_http_uses_configured_services_and_never_demo_fallback(runtime, case, monkeypatch):
    import json
    from http.server import ThreadingHTTPServer
    from threading import Thread
    from urllib.error import HTTPError
    from urllib.request import Request, build_opener, ProxyHandler
    from src.orchestrator import web_app
    monkeypatch.setattr(web_app, '_DOSSIER_SERVER_RUNTIME', runtime['runtime'])
    monkeypatch.setattr(web_app, '_demo_actor', lambda:pytest.fail('No demo identity in configured mode'))
    monkeypatch.setattr(web_app, '_demo_cards', lambda:pytest.fail('No demo references in configured mode'))
    server=ThreadingHTTPServer(('127.0.0.1',0),web_app.AppHandler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    opener=build_opener(ProxyHandler({}))
    def post():
        req=Request(f'http://127.0.0.1:{server.server_port}/api/dossiers/extract',
            data=json.dumps({'dossier_id':case['dossier'],'document_id':'pay','language':'fr'}).encode(),
            headers={'Content-Type':'application/json'})
        with opener.open(req,timeout=10) as result:return json.load(result)
    try:
        assert post()['review']['review_trust']=='authenticated_session'
        runtime['session']=None
        with pytest.raises(HTTPError) as error:post()
        assert error.value.code==403
    finally:
        server.shutdown();server.server_close();thread.join(timeout=5)


def test_authorization_revoked_during_context_blocks_before_ds4(runtime, case):
    calls=[]
    def context(**kwargs):
        runtime['allowed']=False
        return builder(**kwargs)
    def backend(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(run=lambda **unused:reports(case))
    runtime['runtime']=DossierServerRuntime(**{**runtime['config'],
        'contract_context_builder':context,'strict_backend':backend})
    read_and_confirm(runtime, case)
    with pytest.raises(BackendTrustError):
        runtime['runtime'].handle('analyze', {'dossier_id':case['dossier']}, transport=object())
    assert not calls


def test_catalogue_uses_server_cards_and_session(runtime, case):
    actor,cards=runtime['runtime'].catalogue(transport=object())
    assert actor==case['actor'] and cards==case['cards']
    runtime['active']=False
    with pytest.raises(BackendTrustError):runtime['runtime'].catalogue(transport=object())


@pytest.mark.parametrize('defect', ['none','unregistered','foreign_card','revoked','missing_provider'])
def test_upload_requires_server_storage_and_independent_reference(runtime, case, defect):
    calls=[]
    document={'document_id':'new-doc','file_name':'new.pdf','mime_type':'application/pdf',
        'storage_ref':'tradrly://cards/company/documents/new-doc'}
    def upload(**kwargs):
        calls.append(kwargs)
        if defect!='unregistered':case['cards'][0]['data']['documents'].append(document)
        if defect=='revoked':runtime['active']=False
        return deepcopy(document)
    runtime['runtime'].upload_document=upload if defect!='missing_provider' else None
    card_id='foreign' if defect=='foreign_card' else 'company'
    if defect=='none':
        result=runtime['runtime'].upload(transport=object(),body=b'fictional fixture bytes',
            mime_type='application/pdf',card_id=card_id)
        assert result==document and calls[0]['session']==case['session']
    else:
        with pytest.raises(BackendTrustError):
            runtime['runtime'].upload(transport=object(),body=b'fictional fixture bytes',
                mime_type='application/pdf',card_id=card_id)
        if defect in {'foreign_card','missing_provider'}:assert not calls


def test_http_catalogue_and_upload_use_configured_services(runtime, case, monkeypatch):
    import json
    from http.server import ThreadingHTTPServer
    from threading import Thread
    from urllib.error import HTTPError
    from urllib.request import Request, build_opener, ProxyHandler
    from src.orchestrator import web_app
    monkeypatch.setattr(web_app,'_DOSSIER_SERVER_RUNTIME',runtime['runtime'])
    monkeypatch.setattr(web_app,'_demo_actor',lambda:pytest.fail('Demo actor forbidden'))
    monkeypatch.setattr(web_app,'_demo_cards',lambda:pytest.fail('Demo cards forbidden'))
    document={'document_id':'fixture-import','file_name':'fixture.pdf', 'mime_type':'application/pdf',
        'storage_ref':'tradrly://cards/company/documents/fixture-import'}
    def upload(**kwargs):
        case['cards'][0]['data']['documents'].append(document)
        return document
    runtime['runtime'].upload_document=upload
    server=ThreadingHTTPServer(('127.0.0.1',0),web_app.AppHandler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    opener=build_opener(ProxyHandler({}));base=f'http://127.0.0.1:{server.server_port}'
    try:
        with opener.open(base+'/api/cards',timeout=10) as result:
            cards=json.load(result)['cards']
        assert [c['card_id'] for c in cards]==['company']
        req=Request(base+'/api/documents/upload',data=b'fictional bytes',headers={
            'Content-Type':'application/pdf','X-Card-Id':'company'})
        with opener.open(req,timeout=10) as result:assert json.load(result)['document']==document
        runtime['active']=False
        with pytest.raises(HTTPError) as error:opener.open(base+'/api/cards',timeout=10)
        assert error.value.code==403
    finally:
        server.shutdown();server.server_close();thread.join(timeout=5)
