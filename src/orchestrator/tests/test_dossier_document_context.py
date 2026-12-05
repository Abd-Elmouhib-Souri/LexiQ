"""Adaptation serveur uniquement ; fournisseurs contrôlés, sans authentification réelle revendiquée."""
from copy import deepcopy
from types import SimpleNamespace
import pytest

from src.orchestrator.dossier_analysis import DossierReviewWorkflow,fingerprint
from src.orchestrator.dossier_document_context import build_documentary_context
from src.orchestrator.strict_ds4_backend import BackendTrustError
from src.orchestrator.tests.test_dossier_analysis import case,response,extract,confirm


def builder(**kwargs):
    return {'case_id':kwargs['case_id'],'subject_id':kwargs['subject_id'],
        'contract_context':{'original_response':deepcopy(kwargs['contract_response']),
            'case_id':kwargs['case_id'],'subject_id':kwargs['subject_id'],'document_id':kwargs['contract_response']['document_id'],
            'evidence_id':kwargs['contract_evidence_id'],'legal_conclusion':None,'lawyer_validated':False,
            'eligible_for_payroll_calculation':False,'observations':[]},
        **{k:{'user_confirmed':False} for k in ('contractual_salary','printed_salary','contractual_work_hours','printed_work_hours','contractual_salary_unit','printed_pay_mode')},
        'original_payslip_response':deepcopy(kwargs['payslip_response']),
        'legal_conclusion':None,'lawyer_validated':False,'salary_claim':None,
        'eligible_for_payroll_calculation':False,'payroll_period_inferred':False,
        'unit_conversion_performed':False,'legal_contradiction_established':False}


def reports(c):
    r={'case_id':c['dossier'],'legal_conclusion':None,'lawyer_validated':False}
    return {'case_id':c['dossier'],'legal_conclusion':None,'lawyer_validated':False,
        'coverage_validated':True,'coverage_summary':{'ds3_document_count':2},'deliverable_s7':r,'report_s8':r}


@pytest.fixture
def server_snapshot(case):
    captured=[]
    def factory(**kwargs):captured.append(kwargs['snapshot']);return SimpleNamespace(run=lambda **unused:reports(case))
    flow=DossierReviewWorkflow(ds3=response,strict_backend=factory,clock=lambda:100)
    for doc in ['pay','contract']:confirm(flow,case,extract(flow,case,doc,case['session'])['review'],case['session'])
    flow.handoff({'dossier_id':case['dossier']},cards=case['cards'],actor=case['actor'],session=case['session'])
    return captured[0]


def build(snapshot,**kwargs):
    return build_documentary_context(snapshot,contract_document_id='contract',payslip_document_id='pay',builder=builder,now=100,**kwargs)


def test_actual_snapshot_maps_by_id_not_order_and_preserves_originals(server_snapshot):
    before=deepcopy(server_snapshot);calls=[]
    def capture(**kwargs):calls.append(deepcopy(kwargs));kwargs['contract_response']['warnings'].append('only builder copy');return builder(**{**kwargs,'contract_response':before['documents'][1]['response']})
    result=build_documentary_context(server_snapshot,contract_document_id='contract',payslip_document_id='pay',builder=capture,now=100)
    assert server_snapshot==before and calls[0]['contract_response']['document_id']=='contract'
    assert result['scope']=='documentary_context_only'
    assert result['context']['legal_conclusion'] is None and result['context']['eligible_for_payroll_calculation'] is False
    assert calls[0]['subject_id']==server_snapshot['subject_id']
    assert calls[0]['contract_evidence_id']!=calls[0]['payslip_evidence_id']
    assert all(r['confirmed_fields']==['base_salary','employee_name'] for r in result['review_receipts'])


@pytest.mark.parametrize('mutation',['case','subject','name','hash','type','citation','duplicate_citation','evidence','expiry',
    'review_expiry','unconfirmed_name','low_confidence','partial_primes','missing_prime','incomplete','extra_document','wrong_pair'])
def test_invalid_snapshot_never_calls_document_builder(server_snapshot,mutation):
    s=deepcopy(server_snapshot);calls=[];p=s['documents'][0];r=p['response']
    if mutation=='case':r['case_id']='other'
    if mutation=='subject':s['subject_id']='other'
    if mutation=='name':s['dossier']['subject_name']='other'
    if mutation=='type':r['result']['document_type']='contrat_travail'
    if mutation=='citation':r['citations'][0]['document_id']='other'
    if mutation=='duplicate_citation':r['citations'].append(deepcopy(r['citations'][0]))
    if mutation=='evidence':p['evidence_id']='other'
    if mutation=='expiry':s['expires_at']=100
    if mutation=='review_expiry':p['review_expires_at']=99
    if mutation=='unconfirmed_name':p['confirmed_fields']=['base_salary']
    if mutation=='low_confidence':r['result']['fields']['base_salary']['confidence']=.89999
    if mutation in {'partial_primes','missing_prime'}:
        r['result']['pay_lines']=[{'label':'Prime','amount':None if mutation=='missing_prime' else '36.000','confidence':.99,
            'citation_id':'c1','unreadable_reason':'valeur_incoherente' if mutation=='missing_prime' else None}]
        p['pay_line_review_status']='all_confirmed';p['confirmed_pay_lines']=[] if mutation=='partial_primes' else [0]
    if mutation=='incomplete':r['result']['complete']=False
    if mutation=='extra_document':s['documents'].append(deepcopy(p))
    p['response_sha256']='wrong' if mutation=='hash' else fingerprint(r)
    def capture(**kwargs):calls.append(kwargs);return builder(**kwargs)
    with pytest.raises(BackendTrustError):build_documentary_context(s,contract_document_id='pay' if mutation=='wrong_pair' else 'contract',
        payslip_document_id='contract' if mutation=='wrong_pair' else 'pay',builder=capture,now=100)
    assert not calls


@pytest.mark.parametrize('mutation',['legal','calculation','original','case','period','conversion','claim','nested_legal','confirmation','nested_confirmation'])
def test_builder_cannot_promote_context_or_replace_originals(server_snapshot,mutation):
    def bad(**kwargs):
        result=builder(**kwargs)
        if mutation=='legal':result['lawyer_validated']=True
        if mutation=='calculation':result['eligible_for_payroll_calculation']=True
        if mutation=='original':result['original_payslip_response']['result']['fields']['base_salary']['value']='999.000'
        if mutation=='case':result['case_id']='other'
        if mutation=='period':result['payroll_period_inferred']=True
        if mutation=='conversion':result['unit_conversion_performed']=True
        if mutation=='claim':result['salary_claim']='Due'
        if mutation=='nested_legal':result['contract_context']['lawyer_validated']=True
        if mutation=='confirmation':result['printed_salary']['user_confirmed']=True
        if mutation=='nested_confirmation':result['contract_context']['observations']=[{'user_confirmed':True}]
        return result
    with pytest.raises(BackendTrustError):build_documentary_context(server_snapshot,
        contract_document_id='contract',payslip_document_id='pay',builder=bad,now=100)


def test_workflow_passes_validated_context_to_backend_with_explicit_server_selection(case):
    calls=[];selections=[]
    def pair(**kwargs):selections.append(kwargs);return {'contract_document_id':'contract','payslip_document_id':'pay'}
    def factory(**kwargs):calls.append(kwargs['snapshot']);return SimpleNamespace(run=lambda **unused:reports(case))
    flow=DossierReviewWorkflow(ds3=response,strict_backend=factory,contract_context_builder=builder,load_document_pair=pair,clock=lambda:100)
    for doc in ['pay','contract']:confirm(flow,case,extract(flow,case,doc,case['session'])['review'],case['session'])
    result=flow.handoff({'dossier_id':case['dossier']},cards=case['cards'],actor=case['actor'],session=case['session'])
    assert result['status']=='complete' and len(calls)==1
    assert selections==[{'organization_id':case['actor'].organization_id,'case_id':case['dossier']}]
    assert calls[0]['documentary_context']['scope']=='documentary_context_only'
    assert calls[0]['documents'][0]['response']['result']['fields']['base_salary']['value']=='641.013'


@pytest.mark.parametrize('kwargs',[{'contract_context_builder':builder},{'load_document_pair':lambda **k:{}},
    {'contract_context_builder':'client','load_document_pair':lambda **k:{}}])
def test_server_configuration_requires_both_callable_dependencies(kwargs):
    with pytest.raises(BackendTrustError):DossierReviewWorkflow(**kwargs)



def test_review_expiring_during_builder_blocks_backend_factory(case):
    called=[]
    def expire(**kwargs):case['now'][0]=200;return builder(**kwargs)
    flow=DossierReviewWorkflow(ds3=response,strict_backend=lambda **kw:called.append(kw),
        contract_context_builder=expire,load_document_pair=lambda **kw:{'contract_document_id':'contract','payslip_document_id':'pay'},
        clock=lambda:case['now'][0])
    for doc in ['pay','contract']:
        confirm(flow,case,extract(flow,case,doc,case['session'])['review'],case['session'])
        flow._reviews[(flow._owner(case['actor']),case['dossier'],doc)]['expires_at']=150
    with pytest.raises(BackendTrustError,match='expiré'):
        flow.handoff({'dossier_id':case['dossier']},cards=case['cards'],actor=case['actor'],session=case['session'])
    assert not called
