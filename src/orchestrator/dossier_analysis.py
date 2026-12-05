"""Revue multi-pièces DS1 et port serveur strict ; aucune confiance HTTP fabriquée."""
import json
import math
import unicodedata
from copy import deepcopy
from hashlib import sha256
from threading import Lock
from time import time
from uuid import uuid4

from src.document_intelligence.contract.v2.models import DS3Request, DS3Response
from src.document_intelligence.service import handle_request

from . import demo_dossiers
from .document_intelligence_requests import build_document_intelligence_request
from .document_intelligence_response import assess_document_fields
from .models import ActiveContext, CardType
from .strict_ds4_backend import BackendTrustError, validate_authenticated_session

PROFILES = {'fiche_de_paie': 'fiche_de_paie', 'contrat_de_travail': 'contrat_travail'}


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def person_name(value):
    text = ''.join(c for c in unicodedata.normalize('NFKD', value.casefold()) if not unicodedata.combining(c))
    return ' '.join(text.split())


class DossierReviewWorkflow:
    """État local borné. Les sessions authentifiées viennent exclusivement du serveur.

    Sans middleware configuré, les revues locales restent possibles mais ne peuvent
    pas être promues rétroactivement en revues authentifiées pour DS4.
    """
    def __init__(self, *, ds3=handle_request, strict_backend=None, cards_provider=None, contract_context_builder=None, load_document_pair=None, verify_session=None, session_cards_provider=None, clock=time):
        self.ds3, self.strict_backend, self.clock = ds3, strict_backend, clock
        self.cards_provider = cards_provider
        if verify_session is not None and not callable(verify_session):
            raise BackendTrustError("Vérificateur de session serveur invalide.")
        self.verify_session = verify_session
        if session_cards_provider is not None and not callable(session_cards_provider):
            raise BackendTrustError("Chargement des références serveur invalide.")
        self.session_cards_provider = session_cards_provider
        if ((contract_context_builder is None)!=(load_document_pair is None)
                or contract_context_builder is not None and not all(callable(x) for x in (contract_context_builder,load_document_pair))):
            raise BackendTrustError('Builder DS4 et sélection serveur des pièces requis ensemble.')
        self.contract_context_builder=contract_context_builder
        self.load_document_pair=load_document_pair
        self._reviews = {}
        self._lock = Lock()

    def _scope(self, dossier_id, document_id, cards, actor):
        dossier = demo_dossiers.read(dossier_id, cards=cards, actor=actor)
        piece = next((p for p in dossier['documents'] if p['document_id'] == document_id), None)
        card = next((c for c in cards if c['card_id'] == dossier['card_id']), None)
        if card is None:
            raise ValueError('Carte du dossier indisponible ou non autorisée.')
        document = next((d for d in card['data']['documents'] if d['document_id'] == document_id), None)
        if piece is None or document is None or piece['declared_type'] not in PROFILES:
            raise ValueError('Cette pièce ne peut pas être extraite dans ce parcours.')
        return dossier, piece, document

    @staticmethod
    def _owner(actor):
        return actor.organization_id, actor.user_id, actor.role

    def _session(self, session, actor):
        if session is None:
            return None
        if self.verify_session is not None and self.verify_session(session) is not True:
            raise BackendTrustError('Session révoquée ou non reconnue par le serveur.')
        if validate_authenticated_session(session, now=self.clock()) != actor:
            raise BackendTrustError('Session et acteur incompatibles.')
        return session

    def _pay_lines(self, record):
        response=record['response']
        citations={c['citation_id']:c for c in response['citations']}
        lines=[]
        for index,line in enumerate(response['result'].get('pay_lines',[])):
            citation=citations.get(line.get('citation_id'))
            reason=(line.get('unreadable_reason') or 'value_missing') if line['amount'] is None else (
                'confidence_below_threshold' if line['confidence']<0.90 else
                'citation_missing' if not citation or not citation.get('excerpt','').strip() else
                'foreign_document' if citation['document_id']!=response['document_id'] else None)
            lines.append({'index':index,**deepcopy(line),'selectable':reason is None,
                'reason':reason,'citation':deepcopy(citation)})
        return lines

    def _public(self, record):
        response = record['response']
        result = response['result']
        assessments = {a.name: a for a in assess_document_fields(
            result=result, citations=response['citations'], minimum_confidence=0.90)}
        citations = {c['citation_id']: c for c in response['citations']}
        return {'review_id': record['review_id'], 'document_id': response['document_id'],
            'document_type': result['document_type'], 'expires_at': record['expires_at'],
            'status': 'confirmed' if record['confirmed_fields'] is not None else 'pending_confirmation',
            'review_trust': 'authenticated_session' if record['session'] else 'local_declared',
            'document_link_confirmed': record['document_link_confirmed'],
            'confirmed_fields': record['confirmed_fields'] or [],
            'complete': result['complete'],
            'pay_lines': self._pay_lines(record),
            'confirmed_pay_lines': list(record.get('confirmed_pay_lines',[])),
            'warnings': deepcopy(response['warnings']),
            'fields': [{'name': name, **deepcopy(field), 'selectable': assessments[name].usable,
                'reason': assessments[name].reason,
                'citation': deepcopy(citations.get(field.get('citation_id')))}
                for name, field in result['fields'].items()]}

    def extract(self, payload, *, cards, actor, session=None):
        if not isinstance(payload, dict) or set(payload) != {'dossier_id','document_id','language'}:
            raise ValueError('Requête de lecture invalide.')
        if payload['language'] not in {'fr','ar'}:
            raise ValueError('Langue invalide.')
        session = self._session(session, actor)
        dossier, piece, document = self._scope(payload['dossier_id'],payload['document_id'],cards,actor)
        binding = fingerprint({'dossier': dossier, 'document': document})
        key = (self._owner(actor), dossier['dossier_id'], document['document_id'])
        with self._lock:
            previous = self._reviews.get(key)
            if (previous and previous['expires_at'] > self.clock() and previous['binding'] == binding
                    and previous['response'].get('case_id') == dossier['dossier_id']):
                initial = previous['session']
                if (initial is None) == (session is None) and (initial is None or initial.session_id == session.session_id):
                    return {'status':'review', 'review': self._public(previous)}
        context = ActiveContext(actor.organization_id, dossier['card_id'], CardType.COMPANY, {
            'document_id':document['document_id'], 'document_file_name':document['file_name'],
            'document_mime_type':document['mime_type'], 'document_storage_ref':document['storage_ref']})
        request = build_document_intelligence_request(request_id='dossier-read-'+uuid4().hex,
            actor=actor, context=context, language=payload['language'])
        request['case_id'] = dossier['dossier_id']
        request['options']['expected_type'] = PROFILES[piece['declared_type']]
        DS3Request.model_validate(request)
        response = self.ds3(deepcopy(request))
        try:
            DS3Response.model_validate(response)
        except ValueError:
            raise ValueError('Réponse DS3 non conforme au contrat.') from None
        if (response['mode'] != 'live' or response['request_id'] != request['request_id']
                or response['card_id'] != dossier['card_id'] or response.get('case_id') != request.get('case_id')
                or response['document_id'] != document['document_id'] or response['operation'] != 'analyze_document'):
            raise ValueError('Provenance DS3 incompatible avec la pièce demandée.')
        if response['status'] != 'ok':
            return {'status':'retry_later' if response['status']=='erreur' and response['retryable'] is True
                and response['erreur']['type']=='TIMEOUT' else 'blocked',
                'retryable':response['status']=='erreur' and response['retryable'] is True,
                'code':response['ds3_code'], 'message_fr':(response.get('erreur') or response.get('refus'))['message_fr']}
        if response['result']['document_type'] != PROFILES[piece['declared_type']]:
            raise ValueError('Le type lu ne correspond pas au type de pièce déclaré.')
        for citation in response['citations']:
            if citation['document_id'] != document['document_id']:
                raise ValueError('Citation issue d’une autre pièce.')
        self._session(session, actor)
        record = {'review_id':'dossier-review-'+uuid4().hex, 'binding':binding,
            'expires_at':min(self.clock()+1800, session.expires_at if session else self.clock()+1800),
            'session':deepcopy(session), 'response':deepcopy(response), 'confirmed_fields':None,
            'document_link_confirmed':False, 'confirmed_pay_lines':[]}
        with self._lock:
            for old in [k for k,v in self._reviews.items() if v['expires_at'] <= self.clock()]:
                del self._reviews[old]
            if len(self._reviews) >= 100 and key not in self._reviews:
                raise ValueError('Limite de revues atteinte.')
            self._reviews[key] = record
        return {'status':'review', 'review':self._public(record)}

    def confirm(self, payload, *, cards, actor, session=None):
        required={'dossier_id','document_id','review_id','confirmed_fields','confirm_document_link'}
        if not isinstance(payload,dict) or not required <= set(payload) or set(payload)-required-{'confirmed_pay_lines'}:
            raise ValueError('Confirmation invalide.')
        dossier, _, document = self._scope(payload['dossier_id'],payload['document_id'],cards,actor)
        self._session(session,actor)
        key = (self._owner(actor),dossier['dossier_id'],document['document_id'])
        with self._lock:
            record = self._reviews.get(key)
            self._validate_record(record,dossier,document,session)
            fields = payload['confirmed_fields']
            if (payload['review_id'] != record['review_id'] or not isinstance(fields,list)
                    or not fields or any(not isinstance(n,str) for n in fields) or len(set(fields)) != len(fields)):
                raise ValueError('Sélection invalide.')
            selectable = {f['name'] for f in self._public(record)['fields'] if f['selectable']}
            if not set(fields) <= selectable or 'employee_name' not in fields:
                raise ValueError('Confirmez le nom et uniquement les champs admissibles (confiance ≥ 0,90).')
            pay_lines=payload.get('confirmed_pay_lines',[])
            if (not isinstance(pay_lines,list) or any(type(i) is not int for i in pay_lines)
                    or len(set(pay_lines))!=len(pay_lines)
                    or not set(pay_lines)<={p['index'] for p in self._pay_lines(record) if p['selectable']}):
                raise ValueError('Confirmez uniquement les primes lisibles, citées et de confiance ≥ 0,90.')
            name = record['response']['result']['fields']['employee_name']['value']
            if person_name(name) != person_name(dossier['subject_name']) or payload['confirm_document_link'] is not True:
                raise ValueError('Nom différent ou association document/personne non confirmée.')
            record['confirmed_fields'] = sorted(fields)
            record['confirmed_pay_lines'] = sorted(pay_lines)
            record['document_link_confirmed'] = True
            return {'status':'confirmed','review':self._public(record)}

    def _validate_record(self, record, dossier, document, session):
        expires = record.get('expires_at') if isinstance(record,dict) else None
        if (not isinstance(expires,(int,float)) or isinstance(expires,bool)
                or not math.isfinite(expires) or expires <= self.clock()
                or record.get('binding') != fingerprint({'dossier':dossier,'document':document})):
            raise ValueError('Revue absente, expirée ou pièce modifiée : recommencez la lecture.')
        original = record['session']
        if original is not None:
            initial_actor = validate_authenticated_session(original, now=self.clock())
            if session is not None and self._owner(initial_actor) != self._owner(session.actor):
                raise BackendTrustError('La session initiale appartient à un autre acteur.')
        if ((original is None) != (session is None) or original is not None and
                (original.session_id != session.session_id or original.expires_at <= self.clock())):
            raise BackendTrustError('La session de préparation doit être conservée.')

    def _confirmed_inputs(self, dossier_id, *, cards, actor, session):
        self._session(session,actor)
        dossier = demo_dossiers.read(dossier_id,cards=cards,actor=actor)
        prepared = []
        blockers = []
        with self._lock:
            for piece in dossier['documents']:
                if piece['declared_type'] not in PROFILES:
                    blockers.append('Type non raccordé : '+piece['declared_type'])
                    continue
                _,_,document = self._scope(dossier['dossier_id'],piece['document_id'],cards,actor)
                record = self._reviews.get((self._owner(actor),dossier['dossier_id'],piece['document_id']))
                try:
                    self._validate_record(record,dossier,document,session)
                except ValueError:
                    blockers.append('Revue absente, expirée ou session différente : '+piece['document_id'])
                    continue
                response = record['response']
                try:
                    DS3Response.model_validate(response)
                except (ValueError, TypeError):
                    blockers.append('Réponse DS3 serveur non conforme : '+piece['document_id'])
                    continue
                citations = response['citations']
                if (response['status'] != 'ok' or response['mode'] != 'live'
                        or response['operation'] != 'analyze_document'
                        or response['case_id'] != dossier['dossier_id'] or response['card_id'] != dossier['card_id']
                        or response['document_id'] != piece['document_id']
                        or response['result']['document_type'] != PROFILES[piece['declared_type']]
                        or len({c['citation_id'] for c in citations}) != len(citations)
                        or any(c['document_id'] != piece['document_id'] for c in citations)):
                    blockers.append('Provenance DS3 serveur incompatible : '+piece['document_id'])
                    continue
                if not record['confirmed_fields'] or not record['document_link_confirmed']:
                    blockers.append('Pièce non confirmée : '+piece['document_id'])
                    continue
                if record['response']['result']['complete'] is not True:
                    blockers.append('Lecture DS3 incomplète : une prime peut avoir été écartée (voir les avertissements) : '+piece['document_id'])
                    continue
                public = self._public(record)
                confirmed = record['confirmed_fields']
                usable = {f['name'] for f in public['fields'] if f['selectable']}
                name = record['response']['result']['fields'].get('employee_name', {}).get('value')
                if (record['document_link_confirmed'] is not True
                        or not isinstance(confirmed, list) or any(not isinstance(n,str) for n in confirmed)
                        or len(set(confirmed)) != len(confirmed) or 'employee_name' not in confirmed
                        or not set(confirmed) <= usable or not isinstance(name,str)
                        or person_name(name) != person_name(dossier['subject_name'])):
                    blockers.append('Confirmation serveur non admissible : '+piece['document_id'])
                    continue
                lines=public['pay_lines']
                selection=record.get('confirmed_pay_lines',[])
                if (not isinstance(selection,list) or any(type(i) is not int for i in selection)
                        or len(set(selection)) != len(selection) or set(selection) != set(range(len(lines)))
                        or any(not line['selectable'] for line in lines)):
                    blockers.append('Primes non confirmées ou non admissibles : '+piece['document_id'])
                    continue
                prepared.append({'document_id':piece['document_id'], 'evidence_id':piece['evidence_id'],
                    'review_id':record['review_id'],
                    'document_reference':deepcopy(document), 'review_expires_at':record['expires_at'],
                    'response':deepcopy(record['response']), 'response_sha256':fingerprint(record['response']),
                    'confirmed_fields':list(record['confirmed_fields']),
                    'confirmed_pay_lines':list(record.get('confirmed_pay_lines',[])),
                    'pay_line_review_status':'all_confirmed' if lines else 'no_lines',
                    'association_status':'user_confirmed', 'review_trust': 'authenticated_session' if session else 'local_declared'})
        if not prepared:
            blockers.append('Aucune pièce confirmée.')
        if session is None:
            blockers.append('Analyse DS4 sécurisée non raccordée au mode local de démonstration.')
        return dossier, prepared, blockers

    @staticmethod
    def _snapshot(dossier, prepared, session):
        return {'dossier':deepcopy(dossier),'subject_id':dossier['subject_id'],
            'documents':deepcopy(prepared),'session_id':session.session_id,
            'expires_at':min(session.expires_at,*(p['review_expires_at'] for p in prepared))}

    def load_confirmed_snapshot(self, *, session, case_id, cards, actor):
        """Reconstruire depuis les revues serveur ; aucun snapshot soumis en entrée."""
        validate_authenticated_session(session, now=self.clock())
        try:
            dossier, prepared, blockers = self._confirmed_inputs(case_id,
                cards=cards, actor=actor, session=session)
        except (ValueError, KeyError, TypeError):
            raise BackendTrustError('Références ou revues serveur non admissibles.') from None
        if blockers:
            raise BackendTrustError('Toutes les pièces doivent être admissibles et confirmées dans la session initiale.')
        snapshot = self._snapshot(dossier, prepared, session)
        self._session(session, actor)
        if snapshot['expires_at'] <= self.clock():
            raise BackendTrustError('Snapshot serveur expiré pendant sa reconstruction.')
        return snapshot

    def handoff(self, payload, *, cards, actor, session=None):
        if not isinstance(payload,dict) or set(payload) != {'dossier_id'}:
            raise ValueError('Requête d’analyse invalide.')
        dossier, prepared, blockers = self._confirmed_inputs(payload['dossier_id'],
            cards=cards, actor=actor, session=session)
        if self.strict_backend is None:
            blockers.append('Fournisseur DS4 multi-documents non configuré côté serveur.')
        if blockers:
            return {'status':'blocked','blockers':blockers,'reviewed_documents':len(prepared),
                'legal_conclusion':None,'lawyer_validated':False}
        snapshot = self._snapshot(dossier, prepared, session)
        if self.contract_context_builder is not None:
            from .dossier_document_context import build_documentary_context
            pair=self.load_document_pair(organization_id=actor.organization_id,case_id=dossier['dossier_id'])
            if not isinstance(pair,dict) or set(pair)!={'contract_document_id','payslip_document_id'}:
                raise BackendTrustError('Sélection documentaire serveur invalide.')
            snapshot['documentary_context']=build_documentary_context(snapshot,
                **pair,builder=self.contract_context_builder,now=self.clock())
            self._session(session,actor)
            if snapshot['expires_at']<=self.clock():
                raise BackendTrustError('Snapshot expiré pendant la préparation documentaire.')
        # Le fournisseur revalide indépendamment autorisations, confirmations,
        # plan DS2/DS5 et intégrité ; aucun résultat ou fournisseur ne vient du HTTP.
        backend = self.strict_backend(snapshot=deepcopy(snapshot),session=session)
        if not callable(getattr(backend,'run',None)):
            raise BackendTrustError('Backend strict serveur invalide.')
        result = backend.run(live=True)
        self._session(session,actor)
        current_cards = (self.session_cards_provider(session=session) if self.session_cards_provider is not None
                         else self.cards_provider() if self.cards_provider is not None else cards)
        with self._lock:
            for item in prepared:
                record = self._reviews.get((self._owner(actor),dossier['dossier_id'],item['document_id']))
                try:
                    current_dossier, _, current_document = self._scope(
                        dossier['dossier_id'], item['document_id'], current_cards, actor)
                    self._validate_record(record,current_dossier,current_document,session)
                except (ValueError, KeyError, StopIteration):
                    raise BackendTrustError('Les autorisations ou références documentaires ont changé pendant l’analyse.') from None
                if (record['review_id'] != item['review_id'] or record['confirmed_fields'] != item['confirmed_fields']
                        or record.get('confirmed_pay_lines',[]) != item['confirmed_pay_lines']):
                    raise BackendTrustError('La revue a changé pendant l’analyse.')
        if (not isinstance(result,dict) or result.get('legal_conclusion','missing') is not None
                or result.get('lawyer_validated') is not False or result.get('case_id') != dossier['dossier_id']
                or result.get('coverage_validated') is not True
                or result.get('coverage_summary',{}).get('ds3_document_count') != len(prepared)):
            raise BackendTrustError('Livrable DS4 hors du périmètre préparatoire.')
        for name in ('deliverable_s7','report_s8'):
            report = result.get(name)
            if (not isinstance(report,dict) or report.get('legal_conclusion','missing') is not None
                    or report.get('lawyer_validated') is not False
                    or report.get('case_id') != dossier['dossier_id']):
                raise BackendTrustError('Rapports DS4 préparatoires requis.')
        return {'status':'complete','analysis':deepcopy(result),'legal_conclusion':None,'lawyer_validated':False}
