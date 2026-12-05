"""Adaptateur interne du snapshot DS1 vers le contexte documentaire DS4 proposé.

Ne constitue ni un fournisseur strict, ni une autorisation, ni un calcul salarial.
Le builder et la sélection des pièces sont configurés côté serveur.
"""
from copy import deepcopy
import math
from time import time

from .dossier_analysis import fingerprint, person_name
from .document_intelligence_response import assess_document_fields
from .strict_ds4_backend import BackendTrustError
from src.document_intelligence.contract.v2.models import DS3Response


def _identifier(value):
    return isinstance(value,str) and bool(value.strip()) and len(value)<=128


def build_documentary_context(snapshot, *, contract_document_id, payslip_document_id,
                              builder, now=None):
    """Préparer seulement la paire sélectionnée explicitement, avec originaux intacts.

    Les confirmations restent des reçus DS1 séparés ; le contexte DS4 n'acquiert
    aucune confiance authentifiée du seul fait de passer par cet adaptateur.
    """
    now=time() if now is None else now
    if not callable(builder) or not isinstance(snapshot,dict):
        raise BackendTrustError('Builder documentaire serveur requis.')
    if not isinstance(now,(int,float)) or isinstance(now,bool) or not math.isfinite(now):
        raise BackendTrustError('Horloge documentaire invalide.')
    source=deepcopy(snapshot)
    dossier=source.get('dossier',{})
    case_id=dossier.get('dossier_id');subject_id=source.get('subject_id')
    if (not _identifier(case_id) or not _identifier(subject_id) or dossier.get('subject_id')!=subject_id
            or not isinstance(dossier.get('subject_name'),str) or not dossier['subject_name'].strip()):
        raise BackendTrustError('Identifiants dossier/sujet serveur requis.')
    if (not _identifier(contract_document_id) or not _identifier(payslip_document_id)
            or contract_document_id==payslip_document_id):
        raise BackendTrustError('Sélection explicite de deux documents distincts requise.')
    docs=source.get('documents');pieces=dossier.get('documents')
    if not isinstance(docs,list) or not isinstance(pieces,list) or len(docs)!=2 or len(pieces)!=2:
        raise BackendTrustError('Ce contexte documentaire couvre exactement un contrat et une fiche ; aucune pièce ignorée.')
    if (any(not isinstance(d,dict) or not _identifier(d.get('document_id')) for d in docs+pieces)
            or {d.get('document_id') for d in docs}!={contract_document_id,payslip_document_id}
            or {d.get('document_id') for d in pieces}!={contract_document_id,payslip_document_id}):
        raise BackendTrustError('Couverture documentaire incompatible avec la sélection serveur.')
    expires=source.get('expires_at')
    if not isinstance(expires,(int,float)) or isinstance(expires,bool) or not math.isfinite(expires) or expires<=now:
        raise BackendTrustError('Snapshot documentaire expiré.')
    indexed={d['document_id']:d for d in docs};receipts=[];evidence=set()
    for ident,kind,declared in [(contract_document_id,'contrat_travail','contrat_de_travail'),
                               (payslip_document_id,'fiche_de_paie','fiche_de_paie')]:
        item=indexed[ident];piece=next(p for p in pieces if p['document_id']==ident)
        original=item.get('response')
        try:DS3Response.model_validate(original)
        except (ValueError,TypeError):raise BackendTrustError('Réponse DS3 documentaire non conforme.') from None
        if (original.get('status')!='ok' or original.get('mode')!='live'
                or original.get('operation')!='analyze_document'
                or original.get('case_id')!=case_id or original.get('card_id')!=dossier.get('card_id')
                or original.get('document_id')!=ident or original['result']['document_type']!=kind
                or piece.get('declared_type')!=declared
                or item.get('document_reference',{}).get('document_id')!=ident
                or fingerprint(original)!=item.get('response_sha256')):
            raise BackendTrustError('Provenance ou empreinte documentaire incompatible.')
        if original['result']['complete'] is not True:
            raise BackendTrustError('Lecture DS3 incomplète : contexte strict refusé.')
        if (not _identifier(item.get('review_id')) or not _identifier(item.get('evidence_id'))
                or item['evidence_id'] in evidence or piece.get('evidence_id')!=item['evidence_id']
                or item.get('association_status')!='user_confirmed'
                or item.get('review_trust') not in {'local_declared','authenticated_session'}):
            raise BackendTrustError('Références de preuve ou revue incompatibles.')
        evidence.add(item['evidence_id'])
        review_expires=item.get('review_expires_at')
        if (not isinstance(review_expires,(int,float)) or isinstance(review_expires,bool)
                or not math.isfinite(review_expires) or review_expires<=now or expires>review_expires):
            raise BackendTrustError('Revue documentaire expirée ou expiration élargie.')
        citations=original['citations'];by_id={c['citation_id']:c for c in citations}
        if len(by_id)!=len(citations) or any(c['document_id']!=ident for c in citations):
            raise BackendTrustError('Citations documentaires étrangères ou dupliquées.')
        confirmed=item.get('confirmed_fields')
        allowed={a.name for a in assess_document_fields(result=original['result'],citations=citations,minimum_confidence=.90) if a.usable}
        if (not isinstance(confirmed,list) or any(not isinstance(n,str) for n in confirmed)
                or len(set(confirmed))!=len(confirmed) or 'employee_name' not in confirmed or not set(confirmed)<=allowed):
            raise BackendTrustError('Confirmation documentaire absente ou non admissible.')
        name=original['result']['fields']['employee_name']['value']
        if not isinstance(name,str) or person_name(name)!=person_name(dossier['subject_name']):
            raise BackendTrustError('Personne documentaire différente du sujet du dossier.')
        primes=original['result'].get('pay_lines',[]);selection=item.get('confirmed_pay_lines')
        if (not isinstance(selection,list) or any(type(i) is not int for i in selection)
                or len(set(selection))!=len(selection) or set(selection)!=set(range(len(primes)))
                or item.get('pay_line_review_status')!=('all_confirmed' if primes else 'no_lines')):
            raise BackendTrustError('Revue exhaustive des primes requise.')
        for line in primes:
            cite=by_id.get(line.get('citation_id'))
            if (line['amount'] is None or line['confidence']<.90 or line.get('unreadable_reason') is not None
                    or cite is None or not cite['excerpt'].strip()):
                raise BackendTrustError('Prime non admissible dans le contexte strict.')
        receipts.append({'document_id':ident,'evidence_id':item['evidence_id'],'review_id':item['review_id'],
            'response_sha256':item['response_sha256'],'confirmed_fields':list(confirmed),
            'confirmed_pay_lines':list(selection),'review_trust':item['review_trust']})
    contract=indexed[contract_document_id];payslip=indexed[payslip_document_id]
    context=builder(contract_response=deepcopy(contract['response']),payslip_response=deepcopy(payslip['response']),
        case_id=case_id,subject_id=subject_id,contract_evidence_id=contract['evidence_id'],payslip_evidence_id=payslip['evidence_id'])
    nested=context.get('contract_context') if isinstance(context,dict) else None
    if not isinstance(nested,dict):
        raise BackendTrustError('Contexte contractuel structuré requis.')
    if (not isinstance(context,dict) or context.get('case_id')!=case_id or context.get('subject_id')!=subject_id
            or context.get('legal_conclusion','missing') is not None or context.get('lawyer_validated') is not False
            or context.get('eligible_for_payroll_calculation') is not False
            or context.get('payroll_period_inferred') is not False or context.get('unit_conversion_performed') is not False
            or context.get('salary_claim','missing') is not None
            or context.get('legal_contradiction_established') is not False
            or nested.get('original_response')!=contract['response']
            or nested.get('case_id')!=case_id or nested.get('subject_id')!=subject_id
            or nested.get('document_id')!=contract_document_id or nested.get('evidence_id')!=contract['evidence_id']
            or nested.get('legal_conclusion','missing') is not None or nested.get('lawyer_validated') is not False
            or nested.get('eligible_for_payroll_calculation') is not False
            or any(not isinstance(o,dict) or o.get('user_confirmed') is not False for o in nested.get('observations',[]))
            or any(not isinstance(context.get(k),dict) or context[k].get('user_confirmed') is not False
                for k in ('contractual_salary','printed_salary',
                          'contractual_work_hours','printed_work_hours',
                          'contractual_salary_unit','printed_pay_mode'))
            or context.get('original_payslip_response')!=payslip['response']):
        raise BackendTrustError('Le composant documentaire ne doit pas modifier les originaux ni produire de décision.')
    return {'scope':'documentary_context_only','context':deepcopy(context),'review_receipts':receipts,
        'legal_conclusion':None,'lawyer_validated':False}
