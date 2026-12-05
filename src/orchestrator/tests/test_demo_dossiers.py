import pytest
from src.orchestrator import demo_dossiers as dossiers
from src.orchestrator.models import UserIdentity


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(dossiers,'_items',{})
    actor=UserIdentity('org-demo','u','comptable',frozenset({'company-demo-001'}))
    cards=[{'card_id':'company-demo-001','organization_id':'org-demo','card_type':'company',
            'data':{'documents':[{'document_id':'doc-1','label':'Test fiche'},{'document_id':'doc-2','label':'Contrat'}]}}]
    return actor,cards


def create(setup):
    actor,cards=setup
    return dossiers.create({'card_id':'company-demo-001','subject_name':'Ahmed Ben Salah','question':'Je conteste mon salaire.'},cards=cards,actor=actor)


def test_multiple_documents_are_only_declared_associations(setup):
    actor,cards=setup; item=create(setup)
    for identifier,kind in [('doc-1','fiche_de_paie'),('doc-2','contrat_de_travail')]:
        item=dossiers.attach({'dossier_id':item['dossier_id'],'document_id':identifier,'document_type':kind},cards=cards,actor=actor)
    assert len(item['documents'])==2
    assert item['analysis_status']=='not_connected' and item['legal_conclusion'] is None
    assert all(d['identity_verified'] is False for d in item['documents'])
    assert [d['extraction_supported'] for d in item['documents']]==[True,True]
    assert '_owner' not in item


@pytest.mark.parametrize('change',[{'question':''},{'subject_name':''},{'card_id':'other'},{'legal_conclusion':'yes'}])
def test_invalid_creation_is_not_saved(setup,change):
    actor,cards=setup
    data={'card_id':'company-demo-001','subject_name':'Ahmed','question':'Question'}|change
    with pytest.raises(ValueError): dossiers.create(data,cards=cards,actor=actor)
    assert not dossiers._items


@pytest.mark.parametrize('change',[{'document_id':'foreign'},{'document_type':'verified'},{'dossier_id':'unknown'}])
def test_foreign_or_invalid_piece_rejected(setup,change):
    actor,cards=setup; item=create(setup)
    data={'dossier_id':item['dossier_id'],'document_id':'doc-1','document_type':'fiche_de_paie'}|change
    with pytest.raises(ValueError): dossiers.attach(data,cards=cards,actor=actor)
    assert dossiers._items[item['dossier_id']]['documents']==[]


def test_another_actor_cannot_attach_to_dossier(setup):
    actor,cards=setup; item=create(setup)
    foreign=UserIdentity('org-demo','other','comptable',actor.authorized_card_ids)
    with pytest.raises(ValueError):
        dossiers.attach({'dossier_id':item['dossier_id'],'document_id':'doc-1','document_type':'fiche_de_paie'},cards=cards,actor=foreign)


def test_duplicate_and_return_value_mutation_do_not_change_server_record(setup):
    actor,cards=setup; item=create(setup)
    data={'dossier_id':item['dossier_id'],'document_id':'doc-1','document_type':'fiche_de_paie'}
    result=dossiers.attach(data,cards=cards,actor=actor)
    result['documents'].clear()
    assert len(dossiers._items[item['dossier_id']]['documents'])==1
    with pytest.raises(ValueError): dossiers.attach(data,cards=cards,actor=actor)



def test_subject_and_evidence_identifiers_are_server_owned_stable_and_distinct(setup):
    actor,cards=setup;first=create(setup);second=create(setup)
    assert first['subject_id']!=second['subject_id']
    for doc,kind in [('doc-1','fiche_de_paie'),('doc-2','contrat_de_travail')]:
        item=dossiers.attach({'dossier_id':first['dossier_id'],'document_id':doc,'document_type':kind},cards=cards,actor=actor)
    again=dossiers.read(first['dossier_id'],cards=cards,actor=actor)
    assert again['subject_id']==first['subject_id']
    assert len({p['evidence_id'] for p in again['documents']})==2
    assert again['documents']==item['documents']
    data={'card_id':'company-demo-001','subject_name':'Ahmed','question':'Question','subject_id':'client-forged'}
    with pytest.raises(ValueError):dossiers.create(data,cards=cards,actor=actor)
    payload={'dossier_id':second['dossier_id'],'document_id':'doc-1','document_type':'fiche_de_paie','evidence_id':'client-forged'}
    with pytest.raises(ValueError):dossiers.attach(payload,cards=cards,actor=actor)
