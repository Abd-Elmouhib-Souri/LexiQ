"""Composition serveur du dossier : aucune identité ni fournisseur fourni par HTTP."""
from time import time
from types import SimpleNamespace

from . import demo_dossiers
from .dossier_analysis import DossierReviewWorkflow, fingerprint
from .strict_ds4_backend import BackendTrustError, validate_authenticated_session


class DossierServerRuntime:
    """Adaptateur des services existants, sans authentification locale inventée.

    resolve_session reçoit le transport HTTP côté serveur. verify_session consulte
    le service de sessions (dont la révocation), load_cards charge les références
    autorisées et authorize vérifie l'action pour le dossier. Les callbacks sont
    obligatoires et fournis au démarrage, jamais via un formulaire.
    Le stockage des dossiers/revues reste local en mémoire.
    """
    def __init__(self, *, resolve_session, verify_session, load_cards, authorize,
                 strict_backend, contract_context_builder, load_document_pair,
                 ds3, upload_document=None, clock=time):
        dependencies = (resolve_session, verify_session, load_cards, authorize,
                        strict_backend, contract_context_builder, load_document_pair, ds3, clock)
        if not all(callable(item) for item in dependencies):
            raise BackendTrustError('Services serveur complets requis pour le dossier strict.')
        self.resolve_session = resolve_session
        self.verify_session = verify_session
        self.load_cards = load_cards
        self.authorize = authorize
        self.clock = clock
        if upload_document is not None and not callable(upload_document):
            raise BackendTrustError("Service de stockage serveur invalide.")
        self.upload_document = upload_document
        def checked_backend(*, snapshot, session):
            case_id = snapshot['dossier']['dossier_id']
            self._check(session, 'analyze', case_id)
            backend = strict_backend(snapshot=snapshot, session=session)
            if not callable(getattr(backend, 'run', None)):
                raise BackendTrustError('Fournisseur DS4 serveur invalide.')
            def run(*, live):
                self._check(session, 'analyze', case_id)
                result = backend.run(live=live)
                self._check(session, 'analyze', case_id)
                return result
            return SimpleNamespace(run=run)
        self.workflow = DossierReviewWorkflow(ds3=ds3, strict_backend=checked_backend,
            contract_context_builder=contract_context_builder, load_document_pair=load_document_pair,
            verify_session=verify_session, session_cards_provider=load_cards, clock=clock)

    def _check(self, session, action, case_id):
        actor = validate_authenticated_session(session, now=self.clock())
        if (self.verify_session(session) is not True
                or self.authorize(session=session, action=action, case_id=case_id) is not True):
            raise BackendTrustError('Session ou autorisation dossier refusée par le serveur.')
        return actor

    def load_confirmed_snapshot(self, *, session, case_id):
        """Référence DS4 indépendante : revues et dossiers serveur uniquement.

        Ne reçoit ni snapshot, ni liste de confirmations du fournisseur ou du HTTP.
        Deux lectures contrôlées refusent les changements pendant la reconstruction.
        Aucun appel au builder documentaire ou au fournisseur DS4 n'est effectué.
        """
        if not isinstance(case_id, str) or not case_id.strip():
            raise BackendTrustError('Identifiant dossier serveur requis.')
        actor = self._check(session, 'analyze', case_id)
        def read():
            cards = self.load_cards(session=session)
            if not isinstance(cards, list):
                raise BackendTrustError('Références documentaires serveur invalides.')
            return self.workflow.load_confirmed_snapshot(session=session, case_id=case_id,
                cards=cards, actor=actor)
        snapshot = read()
        self._check(session, 'analyze', case_id)
        current = read()
        self._check(session, 'analyze', case_id)
        if fingerprint(snapshot) != fingerprint(current):
            raise BackendTrustError('Le dossier ou ses confirmations ont changé pendant la reconstruction.')
        if snapshot['expires_at'] <= self.clock():
            raise BackendTrustError('Snapshot serveur expiré.')
        return snapshot

    def catalogue(self, *, transport):
        session = self.resolve_session(transport)
        actor = self._check(session, 'cards', None)
        cards = self.load_cards(session=session)
        if not isinstance(cards, list):
            raise BackendTrustError('Catalogue serveur invalide.')
        self._check(session, 'cards', None)
        return actor, cards

    def upload(self, *, transport, body, mime_type, card_id):
        from .demo_upload import MAX_UPLOAD_BYTES
        if (not isinstance(body, bytes) or not 0 < len(body) <= MAX_UPLOAD_BYTES
                or mime_type not in {'application/pdf','image/png','image/jpeg'}):
            raise ValueError('Import vide, trop volumineux ou format non accepté.')
        session = self.resolve_session(transport)
        actor = self._check(session, 'upload', None)
        if self.upload_document is None:
            raise BackendTrustError('Stockage documentaire serveur non raccordé.')
        cards = self.load_cards(session=session)
        if not isinstance(cards, list) or not any(c.get('card_id') == card_id
                and c.get('organization_id') == actor.organization_id and c.get('card_type') == 'company'
                and card_id in actor.authorized_card_ids for c in cards):
            raise BackendTrustError('Carte société non autorisée pour cet import.')
        document = self.upload_document(session=session, body=body, mime_type=mime_type, card_id=card_id)
        self._check(session, 'upload', None)
        current = self.load_cards(session=session)
        card = next((c for c in current if c.get('card_id') == card_id
                     and c.get('organization_id') == actor.organization_id), None) if isinstance(current, list) else None
        if (not isinstance(document, dict) or not isinstance(document.get('document_id'), str)
                or not document['document_id'].strip()
                or not isinstance(document.get('file_name'), str) or not document['file_name'].strip()
                or document.get('mime_type') != mime_type
                or document.get('storage_ref') != f"tradrly://cards/{card_id}/documents/{document['document_id']}"
                or card is None
                or document not in card.get('data', {}).get('documents', [])):
            raise BackendTrustError('Import non enregistré dans les références serveur indépendantes.')
        self._check(session, 'upload', None)
        return document

    def handle(self, action, payload, *, transport):
        if action not in {'create', 'attach', 'extract', 'confirm', 'analyze'} or not isinstance(payload, dict):
            raise ValueError('Action dossier invalide.')
        session = self.resolve_session(transport)
        case_id = payload.get('dossier_id')
        actor = self._check(session, action, case_id)
        cards = self.load_cards(session=session)
        if not isinstance(cards, list):
            raise BackendTrustError('Références documentaires serveur invalides.')
        if action in {'create', 'attach'}:
            handler = demo_dossiers.create if action == 'create' else demo_dossiers.attach
            result = {'dossier': handler(payload, cards=cards, actor=actor)}
        else:
            handler = {'extract': self.workflow.extract, 'confirm': self.workflow.confirm,
                       'analyze': self.workflow.handoff}[action]
            result = handler(payload, cards=cards, actor=actor, session=session)
        # Refuser la restitution si la session ou l'autorisation change pendant
        # DS3/DS4. Le fournisseur strict garde ses propres contrôles indépendants.
        self._check(session, action, case_id)
        return result
