"""Organisation locale de pièces déclarées ; aucune décision de confiance DS4."""
from copy import deepcopy
from threading import Lock
from uuid import uuid4

_items = {}
_lock = Lock()
DOCUMENT_TYPES = {'fiche_de_paie','contrat_de_travail','attestation_de_travail','lettre_licenciement','autre'}


def _owner(actor):
    return actor.organization_id, actor.user_id, actor.role


def _authorized_card(card_id, cards, actor):
    return any(c['card_id'] == card_id and c['organization_id'] == actor.organization_id
               and c['card_type'] == 'company' for c in cards) and card_id in actor.authorized_card_ids


def create(payload, *, cards, actor):
    if not isinstance(payload, dict) or set(payload) != {'card_id','subject_name','question'}:
        raise ValueError('Données du dossier invalides.')
    if not _authorized_card(payload['card_id'], cards, actor):
        raise ValueError('Carte société non autorisée.')
    for key, limit in [('subject_name',120),('question',2000)]:
        if not isinstance(payload[key], str) or not 1 <= len(payload[key].strip()) <= limit:
            raise ValueError('Indiquez le nom du sujet et votre question.')
    with _lock:
        if len(_items) >= 10:
            raise ValueError('Limite de démonstration atteinte : 10 dossiers.')
        identifier = 'dossier-' + uuid4().hex
        _items[identifier] = {'dossier_id':identifier,'card_id':payload['card_id'],
            'subject_name':payload['subject_name'].strip(),'subject_id':'dossier-subject-'+uuid4().hex,
            'question':payload['question'].strip(),
            'association_status':'caller_declared','documents':[], 'analysis_status':'not_connected',
            'legal_conclusion':None, '_owner':_owner(actor)}
        return _public(_items[identifier])


def _public(item):
    return deepcopy({k:v for k,v in item.items() if k != '_owner'})


def attach(payload, *, cards, actor):
    if not isinstance(payload, dict) or set(payload) != {'dossier_id','document_id','document_type'}:
        raise ValueError('Pièce invalide.')
    with _lock:
        item = _items.get(payload['dossier_id'])
        if not item or item['_owner'] != _owner(actor) or not _authorized_card(item['card_id'],cards,actor):
            raise ValueError('Dossier indisponible.')
        card = next(c for c in cards if c['card_id'] == item['card_id'])
        document = next((d for d in card['data'].get('documents',[]) if d['document_id'] == payload['document_id']), None)
        if not document or payload['document_type'] not in DOCUMENT_TYPES:
            raise ValueError('Document absent de la carte ou type invalide.')
        if any(d['document_id'] == payload['document_id'] for d in item['documents']):
            raise ValueError('Cette pièce est déjà liée au dossier.')
        if len(item['documents']) >= 10:
            raise ValueError('Limite de 10 pièces par dossier.')
        item['documents'].append({'document_id':document['document_id'],'label':document['label'],
            'evidence_id':'dossier-evidence-'+uuid4().hex,
            'declared_type':payload['document_type'],'association_status':'caller_declared',
            'identity_verified':False,'extraction_supported':payload['document_type'] in {'fiche_de_paie','contrat_de_travail'}})
        return _public(item)


def read(identifier, *, cards, actor):
    """Snapshot autorisé ; aucune métadonnée ni réponse DS3 ne vient du navigateur."""
    with _lock:
        item = _items.get(identifier)
        if not item or item['_owner'] != _owner(actor) or not _authorized_card(item['card_id'], cards, actor):
            raise ValueError('Dossier indisponible.')
        card = next(c for c in cards if c['card_id'] == item['card_id'])
        available = {doc['document_id'] for doc in card['data'].get('documents', [])}
        if any(doc['document_id'] not in available for doc in item['documents']):
            raise ValueError('Une pièce du dossier est devenue indisponible.')
        return _public(item)
