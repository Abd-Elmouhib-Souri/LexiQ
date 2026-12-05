"""Parcours multi-pièces : sources contrôlées, confirmations et refus avant DS4."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.orchestrator import demo_dossiers
from src.orchestrator.dossier_analysis import DossierReviewWorkflow
from src.orchestrator.models import UserIdentity
from src.orchestrator.strict_ds4_backend import AuthenticatedSession, BackendTrustError


def response(request):
    document=request['document']['document_id']
    def field(value):
        return {'value':value,'value_type':'texte','confidence':0.99,'citation_id':'c1','unreadable_reason':None}
    return {'contract_version':'ds3.v2','request_id':request['request_id'],'case_id':request.get('case_id'),
        'computed_by':'document_intelligence.service','mode':'live','operation':'analyze_document',
        'status':'ok','card_id':request['context']['card_id'],'document_id':document,
        'refus':None,'meta':{'pipeline_version':'test-fixture','processing_ms':1},
        'warnings':[], 'citations':[{'citation_id':'c1','document_id':document,'page':1,'bbox':None,
            'excerpt':'Ahmed Ben Salah ; salaire 641,013 TND'}],
        'result':{'document_type':request['options']['expected_type'],'document_type_confidence':0.99,
            'languages':['fr'],'page_count':1,'complete':True,'summary':'Document fictif',
            'fields':{'employee_name':field('Ahmed Ben Salah'),'base_salary':{
                **field('641.013'),'value_type':'montant','currency':'TND'}},'pay_lines':[]}}


@pytest.fixture
def case(monkeypatch):
    monkeypatch.setattr(demo_dossiers,'_items',{})
    actor=UserIdentity('org','user','lawyer',frozenset({'company'}))
    documents=[{'document_id':d,'file_name':d+'.pdf','mime_type':'application/pdf',
        'label':d,'storage_ref':f'tradrly://cards/company/documents/{d}'} for d in ['pay','contract']]
    cards=[{'card_id':'company','organization_id':'org','card_type':'company','data':{'documents':documents}}]
    dossier=demo_dossiers.create({'card_id':'company','subject_name':'Ahmed Ben Salah','question':'Mon salaire est-il suffisant ?'},cards=cards,actor=actor)
    for document,kind in [('pay','fiche_de_paie'),('contract','contrat_de_travail')]:
        demo_dossiers.attach({'dossier_id':dossier['dossier_id'],'document_id':document,'document_type':kind},cards=cards,actor=actor)
    return {'actor':actor,'cards':cards,'dossier':dossier['dossier_id'],
        'session':AuthenticatedSession(actor,'initial-session',1000),'now':[100.]}


def extract(flow,c,document,session=None):
    return flow.extract({'dossier_id':c['dossier'],'document_id':document,'language':'fr'},
        cards=c['cards'],actor=c['actor'],session=session)


def confirm(flow,c,review,session=None,**changes):
    data={'dossier_id':c['dossier'],'document_id':review['document_id'],'review_id':review['review_id'],
        'confirmed_fields':['employee_name','base_salary'],'confirm_document_link':True}|changes
    return flow.confirm(data,cards=c['cards'],actor=c['actor'],session=session)


def test_contract_and_payslip_keep_distinct_originals_and_correct_profiles(case):
    calls=[]
    def handler(req):calls.append(deepcopy(req));return response(req)
    flow=DossierReviewWorkflow(ds3=handler,clock=lambda:case['now'][0])
    for document in ['pay','contract']:
        review=extract(flow,case,document)['review']
        assert review['review_trust']=='local_declared'
        confirm(flow,case,review)
    assert [c['options']['expected_type'] for c in calls]==['fiche_de_paie','contrat_travail']
    assert calls[0]['document']['document_id']!=calls[1]['document']['document_id']
    assert all(c['case_id']==case['dossier'] and c['context']['card_type']=='company' for c in calls)
    result=flow.handoff({'dossier_id':case['dossier']},cards=case['cards'],actor=case['actor'])
    assert result['status']=='blocked' and result['reviewed_documents']==2
    assert result['legal_conclusion'] is None and result['lawyer_validated'] is False
    assert len(result['blockers'])==2  # aucun middleware ni fournisseur simulé implicitement


@pytest.mark.parametrize('mutation',['foreign_document','foreign_card','foreign_request','mock','foreign_citation','wrong_type','foreign_case','missing_case'])
def test_foreign_or_mock_sources_never_create_review(case,mutation):
    def handler(req):
        r=response(req)
        if mutation=='foreign_case':r['case_id']='other'
        if mutation=='missing_case':r.pop('case_id')
        if mutation=='foreign_document':r['document_id']='other'
        if mutation=='foreign_card':r['card_id']='other'
        if mutation=='foreign_request':r['request_id']='other'
        if mutation=='mock':r['mode']='mock';r['computed_by']='document_intelligence.mock'
        if mutation=='foreign_citation':r['citations'][0]['document_id']='other'
        if mutation=='wrong_type':r['result']['document_type']='facture'
        return r
    flow=DossierReviewWorkflow(ds3=handler,clock=lambda:100)
    with pytest.raises(ValueError):extract(flow,case,'pay')
    assert not flow._reviews


def test_threshold_is_not_rounded_and_confirmation_cannot_override_it(case):
    def handler(req):
        r=response(req);r['result']['fields']['base_salary']['confidence']=0.89999;return r
    flow=DossierReviewWorkflow(ds3=handler,clock=lambda:100)
    review=extract(flow,case,'pay')['review']
    assert next(f for f in review['fields'] if f['name']=='base_salary')['selectable'] is False
    with pytest.raises(ValueError):confirm(flow,case,review)


@pytest.mark.parametrize('mutation',['name','link','selection','response_injection'])
def test_identity_link_and_selection_cannot_be_bypassed(case,mutation):
    def handler(req):
        r=response(req)
        if mutation=='name':r['result']['fields']['employee_name']['value']='Karim Haddad'
        return r
    flow=DossierReviewWorkflow(ds3=handler,clock=lambda:100)
    review=extract(flow,case,'pay')['review']
    changes={'link':{'confirm_document_link':False},'selection':{'confirmed_fields':['employee_name','invented']},
        'response_injection':{'response':response({'document':{'document_id':'fake'},'request_id':'x','context':{'card_id':'company'},'options':{'expected_type':'fiche_de_paie'}})}}.get(mutation,{})
    with pytest.raises(ValueError):confirm(flow,case,review,**changes)


def test_same_actor_different_session_cannot_confirm(case):
    flow=DossierReviewWorkflow(ds3=response,clock=lambda:100)
    review=extract(flow,case,'pay',case['session'])['review']
    with pytest.raises(BackendTrustError):
        confirm(flow,case,review,replace(case['session'],session_id='new-session'))


def test_local_review_cannot_be_promoted_to_authenticated_review(case):
    flow=DossierReviewWorkflow(ds3=response,clock=lambda:100)
    review=extract(flow,case,'pay')['review']
    with pytest.raises(BackendTrustError):confirm(flow,case,review,case['session'])


@pytest.mark.parametrize('mutation',['expiry','metadata','access'])
def test_expired_changed_or_no_longer_authorized_review_is_rejected(case,mutation):
    flow=DossierReviewWorkflow(ds3=response,clock=lambda:case['now'][0])
    review=extract(flow,case,'pay')['review']
    if mutation=='expiry':case['now'][0]=2000
    if mutation=='metadata':case['cards'][0]['data']['documents'][0]['storage_ref']='tradrly://changed'
    if mutation=='access':case['actor']=replace(case['actor'],authorized_card_ids=frozenset())
    with pytest.raises(ValueError):confirm(flow,case,review)


def test_strict_provider_receives_only_server_originals_after_all_confirmations(case):
    snapshots=[]
    def backend(*,snapshot,session):
        snapshots.append(deepcopy(snapshot))
        result={'case_id':case['dossier'],'legal_conclusion':None,'lawyer_validated':False,
            'coverage_validated':True,'coverage_summary':{'ds3_document_count':2},
            'deliverable_s7':{'case_id':case['dossier'],'legal_conclusion':None,'lawyer_validated':False},
            'report_s8':{'case_id':case['dossier'],'legal_conclusion':None,'lawyer_validated':False}}
        return SimpleNamespace(run=lambda **kwargs:result)
    flow=DossierReviewWorkflow(ds3=response,strict_backend=backend,clock=lambda:100)
    for document in ['pay','contract']:
        confirm(flow,case,extract(flow,case,document,case['session'])['review'],case['session'])
    result=flow.handoff({'dossier_id':case['dossier']},cards=case['cards'],actor=case['actor'],session=case['session'])
    assert result['status']=='complete' and len(snapshots)==1
    assert {d['document_id'] for d in snapshots[0]['documents']}=={'pay','contract'}
    assert all(d['response_sha256'] and d['review_trust']=='authenticated_session' for d in snapshots[0]['documents'])
    assert snapshots[0]['expires_at']==1000
    assert snapshots[0]['subject_id']==snapshots[0]['dossier']['subject_id']
    assert len({d['evidence_id'] for d in snapshots[0]['documents']})==2
    assert all(d['evidence_id'].startswith('dossier-evidence-') for d in snapshots[0]['documents'])


def test_unread_piece_blocks_backend_and_empty_dossier_is_not_complete(case):
    calls=[]
    flow=DossierReviewWorkflow(ds3=response,strict_backend=lambda **kw:calls.append(kw),clock=lambda:100)
    confirm(flow,case,extract(flow,case,'pay',case['session'])['review'],case['session'])
    result=flow.handoff({'dossier_id':case['dossier']},cards=case['cards'],actor=case['actor'],session=case['session'])
    assert result['status']=='blocked' and not calls


def test_repeated_extraction_reuses_original_and_does_not_drop_confirmations(case):
    calls=[]
    def handler(req):calls.append(req);return response(req)
    flow=DossierReviewWorkflow(ds3=handler,clock=lambda:100)
    review=extract(flow,case,'pay')['review']
    confirm(flow,case,review)
    again=extract(flow,case,'pay')['review']
    assert len(calls)==1 and again['review_id']==review['review_id'] and again['status']=='confirmed'


@pytest.mark.parametrize('mutation',['case','coverage','legal_conclusion','report','expired_session','changed_selection','s8_lawyer','s7_missing_conclusion','s7_lawyer','s8_missing_conclusion','changed_storage','lost_access','removed_document','fresh_server_reference'])
def test_untrusted_or_stale_backend_result_is_never_returned(case,mutation):
    flow=None
    server_cards=deepcopy(case['cards'])
    def provider(**kwargs):
        def run(**unused):
            result={'case_id':case['dossier'],'legal_conclusion':None,'lawyer_validated':False,
                'coverage_validated':True,'coverage_summary':{'ds3_document_count':2},
                'deliverable_s7':{'case_id':case['dossier'],'legal_conclusion':None,'lawyer_validated':False},
                'report_s8':{'case_id':case['dossier'],'legal_conclusion':None,'lawyer_validated':False}}
            if mutation=='s8_lawyer':result['report_s8']['lawyer_validated']=True
            if mutation=='s7_lawyer':result['deliverable_s7']['lawyer_validated']=True
            if mutation=='s7_missing_conclusion':result['deliverable_s7'].pop('legal_conclusion')
            if mutation=='s8_missing_conclusion':result['report_s8'].pop('legal_conclusion')
            if mutation=='fresh_server_reference':server_cards[0]['data']['documents'][0]['storage_ref']='tradrly://new-server-reference'
            if mutation=='changed_storage':case['cards'][0]['data']['documents'][0]['storage_ref']='tradrly://changed'
            if mutation=='lost_access':case['cards'][0]['organization_id']='other'
            if mutation=='removed_document':case['cards'][0]['data']['documents'].pop(0)
            if mutation=='case':result['case_id']='other'
            if mutation=='coverage':result['coverage_summary']['ds3_document_count']=1
            if mutation=='legal_conclusion':result['legal_conclusion']='Somme due'
            if mutation=='report':result['report_s8']['case_id']='other'
            if mutation=='expired_session':case['now'][0]=1100
            if mutation=='changed_selection':
                flow._reviews[(flow._owner(case['actor']),case['dossier'],'pay')]['confirmed_fields']=['employee_name']
            return result
        return SimpleNamespace(run=run)
    flow=DossierReviewWorkflow(ds3=response,strict_backend=provider,
        cards_provider=(lambda:server_cards) if mutation=='fresh_server_reference' else None,
        clock=lambda:case['now'][0])
    for doc in ['pay','contract']:
        confirm(flow,case,extract(flow,case,doc,case['session'])['review'],case['session'])
    with pytest.raises(BackendTrustError):
        flow.handoff({'dossier_id':case['dossier']},cards=case['cards'],actor=case['actor'],session=case['session'])


def test_native_contract_and_payslip_use_real_ds3_pipeline_with_fake_gemini(case,tmp_path):
    """Deux vrais PDF fictifs, lecteur/vérification/normalisation DS3 réels ; réseau remplacé."""
    import json
    import shutil
    from src.document_intelligence.service import handle_request
    from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR, GOLDEN_FILE
    from src.document_intelligence.reading.pdf_natif import read_pdf
    from src.document_intelligence.extraction.assemble import CONTRACT_FIELDS,PAYSLIP_FIELDS
    from src.document_intelligence.tests.test_document_intelligence_contracts import CASES,SequenceClient,_output
    payslip=next(c for c in json.loads(GOLDEN_FILE.read_text(encoding='utf-8'))['cases'] if c['id']=='DS3-01')
    cases={'pay':payslip,'contract':CASES['DS3-C01']}
    calls=[]
    for doc in case['cards'][0]['data']['documents']:
        source=DOCS_DIR/cases[doc['document_id']]['requete']['file_name']
        folder=tmp_path/'cards'/'company'/'documents'/doc['document_id']
        folder.mkdir(parents=True)
        shutil.copy(source,folder/doc['file_name'])
    def ds3(request):
        doc=request['document']; kind=request['options']['expected_type']; c=cases[doc['document_id']]
        native=read_pdf(tmp_path/'cards'/'company'/'documents'/doc['document_id']/doc['file_name'])
        client=SequenceClient(_output(c,native,CONTRACT_FIELDS if kind=='contrat_travail' else PAYSLIP_FIELDS,kind))
        result=handle_request(request,storage_root_dir=tmp_path,client=client)
        calls.append((request,result))
        return result
    flow=DossierReviewWorkflow(ds3=ds3,clock=lambda:100)
    for doc in ['pay','contract']:
        review=extract(flow,case,doc)['review']
        admissible=[f['name'] for f in review['fields'] if f['selectable']]
        confirm(flow,case,review,confirmed_fields=admissible)
    assert len(calls)==2
    assert all(r['mode']=='live' and r['status']=='ok' for _,r in calls)
    assert all(req['case_id']==r['case_id']==case['dossier'] for req,r in calls)
    assert calls[0][1]['document_id']!=calls[1][1]['document_id']
    assert all(c['document_id']==r['document_id'] for _,r in calls for c in r['citations'])


def test_http_extract_confirm_and_analysis_refuse_missing_backend(case,monkeypatch):
    """Les vraies routes HTTP ne reçoivent ni réponse DS3 ni fournisseur du client."""
    import json
    from http.server import ThreadingHTTPServer
    from threading import Thread
    from urllib.request import Request,build_opener,ProxyHandler
    from src.orchestrator import web_app
    monkeypatch.setattr(web_app,'_demo_cards',lambda:case['cards'])
    monkeypatch.setattr(web_app,'_demo_actor',lambda:case['actor'])
    monkeypatch.setattr(web_app,'_DOSSIER_SESSION_RESOLVER',None)
    monkeypatch.setattr(web_app,'_DOSSIER_WORKFLOW',DossierReviewWorkflow(ds3=response,clock=lambda:100))
    server=ThreadingHTTPServer(('127.0.0.1',0),web_app.AppHandler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    opener=build_opener(ProxyHandler({}))
    def post(action,data):
        request=Request(f'http://127.0.0.1:{server.server_port}/api/dossiers/{action}',
            data=json.dumps(data).encode(),headers={'Content-Type':'application/json'})
        with opener.open(request,timeout=10) as result:return json.load(result)
    try:
        for doc in ['pay','contract']:
            review=post('extract',{'dossier_id':case['dossier'],'document_id':doc,'language':'fr'})['review']
            result=post('confirm',{'dossier_id':case['dossier'],'document_id':doc,'review_id':review['review_id'],
                'confirmed_fields':['employee_name','base_salary'],'confirm_document_link':True})
            assert result['status']=='confirmed'
        result=post('analyze',{'dossier_id':case['dossier']})
        assert result['status']=='blocked' and result['reviewed_documents']==2
        assert result['legal_conclusion'] is None and result['lawyer_validated'] is False
    finally:
        server.shutdown();server.server_close();thread.join(timeout=5)


@pytest.mark.parametrize('document_type',['fiche_de_paie','contrat_travail'])
@pytest.mark.parametrize('defect',['none','low_confidence','missing_amount','missing_citation'])
def test_pay_lines_are_visible_and_only_admissible_lines_confirmable(case,document_type,defect):
    doc='pay' if document_type=='fiche_de_paie' else 'contract'
    def handler(req):
        r=response(req)
        line={'label':'Prime de transport','amount':'36.000','confidence':0.90,'citation_id':'c1','unreadable_reason':None}
        if defect=='low_confidence':line['confidence']=0.89999
        if defect=='missing_amount':line.update(amount=None,unreadable_reason='valeur_incoherente')
        if defect=='missing_citation':line['citation_id']=None
        r['result']['pay_lines']=[line];r['result']['complete']=False
        r['warnings']=['Lecture à vérifier.']
        return r
    flow=DossierReviewWorkflow(ds3=handler,clock=lambda:100)
    review=extract(flow,case,doc)['review']
    assert review['complete'] is False and review['warnings']==['Lecture à vérifier.']
    line=review['pay_lines'][0]
    assert line['index']==0 and line['selectable']==(defect=='none')
    assert review['confirmed_pay_lines']==[]
    if defect=='none':
        confirmed=confirm(flow,case,review,confirmed_pay_lines=[0])['review']
        assert confirmed['confirmed_pay_lines']==[0] and confirmed['pay_lines'][0]['citation']['document_id']==doc
    else:
        with pytest.raises(ValueError):confirm(flow,case,review,confirmed_pay_lines=[0])


@pytest.mark.parametrize('selection',[[True],[-1],[99],[0,0],['0'],None])
def test_invalid_prime_selection_is_rejected(case,selection):
    flow=DossierReviewWorkflow(ds3=response,clock=lambda:100)
    review=extract(flow,case,'pay')['review']
    with pytest.raises(ValueError):confirm(flow,case,review,confirmed_pay_lines=selection)


@pytest.mark.parametrize('mutation',['unconfirmed','unreadable','all_confirmed','changed_during_execution'])
def test_backend_never_receives_unreviewed_primes_and_originals_remain_intact(case,mutation):
    captured=[];originals={};flow=None
    def handler(req):
        r=response(req)
        r['result']['pay_lines']=[{'label':'Prime de transport','amount':None if mutation=='unreadable' else '36.000',
            'confidence':0.99,'citation_id':'c1','unreadable_reason':'valeur_incoherente' if mutation=='unreadable' else None}]
        originals[r['document_id']]=deepcopy(r)
        return r
    def provider(*,snapshot,session):
        captured.append(deepcopy(snapshot))
        def run(**unused):
            if mutation=='changed_during_execution':
                flow._reviews[(flow._owner(case['actor']),case['dossier'],'pay')]['confirmed_pay_lines']=[]
            report={'case_id':case['dossier'],'legal_conclusion':None,'lawyer_validated':False}
            return {'case_id':case['dossier'],'legal_conclusion':None,'lawyer_validated':False,
                'coverage_validated':True,'coverage_summary':{'ds3_document_count':2},'deliverable_s7':report,'report_s8':report}
        return SimpleNamespace(run=run)
    flow=DossierReviewWorkflow(ds3=handler,strict_backend=provider,clock=lambda:100)
    for doc in ['pay','contract']:
        review=extract(flow,case,doc,case['session'])['review']
        confirm(flow,case,review,case['session'],confirmed_pay_lines=[0] if mutation in {'all_confirmed','changed_during_execution'} else [])
    if mutation=='changed_during_execution':
        with pytest.raises(BackendTrustError):flow.handoff({'dossier_id':case['dossier']},cards=case['cards'],actor=case['actor'],session=case['session'])
    else:
        result=flow.handoff({'dossier_id':case['dossier']},cards=case['cards'],actor=case['actor'],session=case['session'])
        assert result['status']==('complete' if mutation=='all_confirmed' else 'blocked')
    if mutation in {'unconfirmed','unreadable'}:assert not captured
    else:
        for item in captured[0]['documents']:
            assert item['response']==originals[item['document_id']]
            assert item['confirmed_pay_lines']==[0] and item['pay_line_review_status']=='all_confirmed'


def test_missing_card_does_not_leak_stop_iteration(case,monkeypatch):
    dossier=demo_dossiers.read(case['dossier'],cards=case['cards'],actor=case['actor'])
    monkeypatch.setattr(demo_dossiers,'read',lambda *args,**kwargs:dossier)
    flow=DossierReviewWorkflow(ds3=response,clock=lambda:100)
    with pytest.raises(ValueError,match='Carte du dossier'):flow._scope(case['dossier'],'pay',[],case['actor'])


@pytest.mark.parametrize('incomplete_document',['pay','contract','both'])
@pytest.mark.parametrize('visible_primes',[True,False])
def test_incomplete_ds3_never_claims_exhaustive_prime_review(case,incomplete_document,visible_primes):
    captured=[];originals={}
    def handler(req):
        r=response(req);doc=r['document_id']
        if visible_primes:
            r['result']['pay_lines']=[{'label':'Prime de transport','amount':'36.000',
                'confidence':0.99,'citation_id':'c1','unreadable_reason':None}]
        if incomplete_document in {doc,'both'}:
            r['result']['complete']=False
            r['warnings']=['pay_lines : libellé « Prime de rendement » absent de la ligne p1_l9, ignoré.']
        originals[doc]=deepcopy(r)
        return r
    def backend(**kwargs):
        captured.append(kwargs)
        report={'case_id':case['dossier'],'legal_conclusion':None,'lawyer_validated':False}
        return SimpleNamespace(run=lambda **unused:{'case_id':case['dossier'],
            'legal_conclusion':None,'lawyer_validated':False,'coverage_validated':True,
            'coverage_summary':{'ds3_document_count':2},'deliverable_s7':report,'report_s8':report})
    flow=DossierReviewWorkflow(ds3=handler,strict_backend=backend,clock=lambda:100)
    for doc in ['pay','contract']:
        review=extract(flow,case,doc,case['session'])['review']
        confirm(flow,case,review,case['session'],confirmed_pay_lines=[0] if visible_primes else [])
    result=flow.handoff({'dossier_id':case['dossier']},cards=case['cards'],actor=case['actor'],session=case['session'])
    assert result['status']=='blocked'
    assert not captured
    for doc in ['pay','contract']:
        record=flow._reviews[(flow._owner(case['actor']),case['dossier'],doc)]
        assert record['response']==originals[doc]
        if incomplete_document in {doc,'both'}:
            assert any('Lecture DS3 incomplète' in b and doc in b for b in result['blockers'])
