"""Référence serveur indépendante DS4 ; aucun service d'identité réel simulé comme acquis."""
from copy import deepcopy
from dataclasses import replace

import pytest

from src.orchestrator import demo_dossiers
from src.orchestrator.dossier_analysis import fingerprint
from src.orchestrator.strict_ds4_backend import BackendTrustError
from src.orchestrator.tests.test_dossier_analysis import case, extract, confirm
from src.orchestrator.tests.test_dossier_server import runtime, read_and_confirm


def load(runtime, case, session=None):
    return runtime['runtime'].load_confirmed_snapshot(
        session=case['session'] if session is None else session,case_id=case['dossier'])


def stored_review(runtime, case, doc='pay'):
    return runtime['runtime'].workflow._reviews[
        ((case['actor'].organization_id,case['actor'].user_id,case['actor'].role),case['dossier'],doc)]


def test_loader_matches_original_handoff_without_needing_builder_or_backend(runtime, case):
    read_and_confirm(runtime,case)
    runtime['runtime'].handle('analyze',{'dossier_id':case['dossier']},transport=object())
    expected=deepcopy(runtime['snapshot']);expected.pop('documentary_context')
    runtime['runtime'].workflow.strict_backend=None
    runtime['runtime'].workflow.contract_context_builder=lambda **unused:pytest.fail('Loader must not call DS4')
    result=load(runtime,case)
    assert set(result)=={'dossier','subject_id','documents','session_id','expires_at'}
    assert result==expected
    assert result['session_id']==case['session'].session_id
    assert result['expires_at']==1000
    assert all(d['review_trust']=='authenticated_session' for d in result['documents'])
    assert all(d['response_sha256']==fingerprint(d['response']) for d in result['documents'])


def test_mutating_submitted_snapshot_cannot_change_reference_or_confirmations(runtime,case):
    read_and_confirm(runtime,case)
    original=load(runtime,case)
    forged=deepcopy(original)
    forged['documents'][0]['response']['result']['fields']['base_salary']['value']='9999.000'
    forged['documents'][0]['confirmed_fields']=[]
    forged['documents'][0]['confirmed_pay_lines']=[99]
    assert load(runtime,case)==original
    with pytest.raises(TypeError):runtime['runtime'].load_confirmed_snapshot(
        session=case['session'],case_id=case['dossier'],snapshot=forged)
    original['documents'][0]['confirmed_fields'].clear()
    assert load(runtime,case)['documents'][0]['confirmed_fields']


@pytest.mark.parametrize('defect',['missing','expired','different','foreign_user','foreign_org','revoked','denied'])
def test_session_or_access_invalid_before_reference_load(runtime,case,defect):
    read_and_confirm(runtime,case)
    session=case['session']
    if defect=='missing':session=None
    if defect=='expired':session=replace(session,expires_at=99)
    if defect=='different':session=replace(session,session_id='other')
    if defect=='foreign_user':session=replace(session,actor=replace(case['actor'],user_id='other'))
    if defect=='foreign_org':session=replace(session,actor=replace(case['actor'],organization_id='other'))
    if defect=='revoked':runtime['active']=False
    if defect=='denied':runtime['allowed']=False
    with pytest.raises(BackendTrustError):runtime['runtime'].load_confirmed_snapshot(
        session=session,case_id=case['dossier'])


@pytest.mark.parametrize('defect',['no_review','unconfirmed','no_name','unknown_field','duplicate_field','false_link',
    'wrong_name','incomplete','foreign_case','foreign_citation','duplicate_citation','low_confidence',
    'bad_prime_selection','review_expiry','nan_expiry','foreign_reference','missing_document'])
def test_inadmissible_server_review_is_rejected(runtime,case,defect):
    read_and_confirm(runtime,case)
    record=stored_review(runtime,case)
    if defect=='no_review':runtime['runtime'].workflow._reviews.clear()
    if defect=='unconfirmed':record['confirmed_fields']=None
    if defect=='no_name':record['confirmed_fields']=['base_salary']
    if defect=='unknown_field':record['confirmed_fields'].append('not_a_field')
    if defect=='duplicate_field':record['confirmed_fields'].append('base_salary')
    if defect=='false_link':record['document_link_confirmed']=False
    if defect=='wrong_name':record['response']['result']['fields']['employee_name']['value']='Other Person'
    if defect=='incomplete':record['response']['result']['complete']=False
    if defect=='foreign_case':record['response']['case_id']='foreign'
    if defect=='foreign_citation':record['response']['citations'][0]['document_id']='foreign'
    if defect=='duplicate_citation':record['response']['citations'].append(deepcopy(record['response']['citations'][0]))
    if defect=='low_confidence':record['response']['result']['fields']['base_salary']['confidence']=0.89999
    if defect=='bad_prime_selection':record['confirmed_pay_lines']=[True]
    if defect=='review_expiry':record['expires_at']=99
    if defect=='nan_expiry':record['expires_at']=float('nan')
    if defect=='foreign_reference':case['cards'][0]['data']['documents'][0]['storage_ref']='changed'
    if defect=='missing_document':case['cards'][0]['data']['documents'].pop()
    with pytest.raises(BackendTrustError):load(runtime,case)


def test_local_reviews_cannot_become_authenticated_by_loader(runtime,case):
    flow=runtime['runtime'].workflow
    for doc in ['pay','contract']:
        review=extract(flow,case,doc)['review']
        confirm(flow,case,review)
    with pytest.raises(BackendTrustError):load(runtime,case)


@pytest.mark.parametrize('defect',['confirmation','dossier','reference','revocation','authorization','expiry'])
def test_changes_between_reference_reads_block_return(runtime,case,defect):
    read_and_confirm(runtime,case)
    calls=[]
    def cards(**unused):
        calls.append(True)
        if len(calls)==2:
            if defect=='confirmation':stored_review(runtime,case)['confirmed_fields']=['employee_name']
            if defect=='dossier':demo_dossiers._items[case['dossier']]['question']='Changed question'
            if defect=='reference':case['cards'][0]['data']['documents'][0]['storage_ref']='changed'
            if defect=='revocation':runtime['active']=False
            if defect=='authorization':runtime['allowed']=False
            if defect=='expiry':case['now'][0]=2000
        return case['cards']
    runtime['runtime'].load_cards=cards
    with pytest.raises(BackendTrustError):load(runtime,case)
    assert len(calls)==2


def test_current_valid_server_selection_is_read_instead_of_old_snapshot(runtime,case):
    read_and_confirm(runtime,case)
    before=load(runtime,case)
    stored_review(runtime,case)['confirmed_fields']=['employee_name']
    after=load(runtime,case)
    assert after!=before
    assert after['documents'][0]['confirmed_fields']==['employee_name']


def test_expiry_is_never_extended_by_later_session_or_loader(runtime,case):
    read_and_confirm(runtime,case)
    stored_review(runtime,case)['expires_at']=300
    later=replace(case['session'],expires_at=5000)
    assert load(runtime,case,later)['expires_at']==300


def test_preparation_session_cannot_belong_to_another_actor(runtime,case):
    read_and_confirm(runtime,case)
    record=stored_review(runtime,case)
    record['session']=replace(record['session'], actor=replace(case['actor'],user_id='foreign'))
    with pytest.raises(BackendTrustError):load(runtime,case)
