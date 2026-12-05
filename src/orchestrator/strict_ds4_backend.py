"""Fournisseurs DS1 configurés côté serveur pour l'orchestrateur strict DS4.

Le stockage et l'authentification sont des dépendances serveur obligatoires.
Aucun fournisseur, manifeste ou indicateur de confiance ne vient d'une requête HTTP.
"""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
import math
from threading import Lock
from time import time

from .models import UserIdentity
from src.track_a_legal.v1_ds3_review_integrity import canonical_fingerprint, build_review_integrity_binding
from src.track_a_legal.tools.ds3_v1_document_facts import convert_ds3_facts_to_v1
from src.track_a_legal.v1_e2e_orchestrator import StrictDS4E2EOrchestrator
from src.track_a_legal.v1_e2e_salary_correlation import validate_salary_correlation


class BackendTrustError(ValueError):
    """Refus avant restitution ou recherche lorsque la confiance serveur manque."""


@dataclass(frozen=True)
class AuthenticatedSession:
    """Résultat middleware ; expires_at est un timestamp Unix UTC en secondes."""

    actor: UserIdentity
    session_id: str
    expires_at: float


def validate_authenticated_session(session, *, now: float | None = None) -> UserIdentity:
    """Valider le résultat typé du middleware serveur, jamais des données client."""
    now = time() if now is None else now
    if not isinstance(now, (int, float)) or isinstance(now, bool) or not math.isfinite(now):
        raise BackendTrustError('Invalid server clock')
    if (not isinstance(session, AuthenticatedSession) or not isinstance(session.actor, UserIdentity)
            or not isinstance(session.session_id, str) or not session.session_id.strip()
            or not isinstance(session.expires_at, (int, float)) or isinstance(session.expires_at, bool)
            or not math.isfinite(session.expires_at) or session.expires_at <= now):
        raise BackendTrustError('Authenticated unexpired server session required')
    return session.actor


@dataclass(frozen=True)
class ServerExecutionRecord:
    """Snapshot sauvegardé par le serveur après autorisation et confirmations.

    coverage_manifest et correlation_manifest proviennent du plan serveur indépendant.
    inputs contient les originaux DS3 et échanges DS5 conservés par les services DS1.
    expires_at utilise le temps Unix UTC en secondes, comme la session middleware.
    """

    owner: tuple[str, str, str]
    session_id: str
    expires_at: float
    inputs: dict
    coverage_manifest: dict
    correlation_manifest: dict
    revoked: bool = False
    conditional_context_required: bool | None = None
    joint_handoff_required: bool = False


class MemoryExecutionStore:
    """Stockage serveur local borné ; à remplacer par le backend persistant en production.

    save est réservé au coordinateur serveur, pas à un endpoint de données client.
    Les copies empêchent une mutation par l'appelant après sauvegarde ou lecture.
    """

    def __init__(self, *, capacity: int = 32):
        if not isinstance(capacity, int) or isinstance(capacity, bool) or capacity < 1:
            raise ValueError('Invalid execution-store capacity')
        self._entries = {}
        self._capacity = capacity
        self._lock = Lock()

    def save(self, record: ServerExecutionRecord) -> None:
        if not isinstance(record, ServerExecutionRecord):
            raise BackendTrustError('Server execution record required')
        request = record.inputs['request']
        key = (record.owner[0], request['case_id'], request['request_id'])
        with self._lock:
            if key in self._entries:
                raise BackendTrustError('Execution already registered')
            if len(self._entries) >= self._capacity:
                raise BackendTrustError('Execution store full')
            self._entries[key] = deepcopy(record)

    def load(self, *, organization_id: str, case_id: str, request_id: str) -> ServerExecutionRecord:
        with self._lock:
            record = self._entries.get((organization_id, case_id, request_id))
            if record is None:
                raise BackendTrustError('Execution not registered')
            return deepcopy(record)

    def revoke(self, *, organization_id: str, case_id: str, request_id: str) -> None:
        from dataclasses import replace
        with self._lock:
            key = (organization_id, case_id, request_id)
            if key not in self._entries:
                raise BackendTrustError('Execution not registered')
            self._entries[key] = replace(self._entries[key], revoked=True)


class TrustedDS4Backend:
    """Raccorde les cinq fournisseurs DS4 à des références serveur indépendantes.

    authorize doit revalider l'accès au dossier et l'actualité du plan (y compris
    les documents de la carte) à chaque appel. Aucun acteur de démonstration n'est
    automatiquement considéré authentifié. La v1 locale vérifie les revues de la
    session courante uniquement ; les revues d'autres sessions sont refusées.
    """

    def __init__(self, *, case_id: str, request_id: str, authenticate: Callable,
                 authorize: Callable, load_record: Callable, retrieval: Callable | None = None,
                 clock: Callable = time):
        if not all(callable(c) for c in (authenticate, authorize, load_record, clock)):
            raise BackendTrustError('Server authentication, authorization and storage required')
        if not all(isinstance(x, str) and x.strip() for x in (case_id, request_id)):
            raise BackendTrustError('Execution identifiers required')
        if retrieval is not None and not callable(retrieval):
            raise BackendTrustError('Invalid server retrieval configuration')
        self.case_id, self.request_id = case_id, request_id
        self.authenticate, self.authorize, self.load_record = authenticate, authorize, load_record
        self.retrieval, self.clock = retrieval, clock
        self._fingerprint = None
        self._state_lock = Lock()
        self._run_lock = Lock()
        self._results = {}

    def _state(self, *, case_id=None, request_id=None):
        if case_id not in (None, self.case_id) or request_id not in (None, self.request_id):
            raise BackendTrustError('Execution scope mismatch')
        session = self.authenticate()
        now = self.clock()
        if not isinstance(now, (int, float)) or isinstance(now, bool) or not math.isfinite(now):
            raise BackendTrustError('Invalid server clock')
        actor = validate_authenticated_session(session, now=now)
        if (self.case_id not in actor.authorized_card_ids
                or self.authorize(actor=actor, case_id=self.case_id, request_id=self.request_id) is not True):
            raise BackendTrustError('Current case authorization required')
        record = self.load_record(organization_id=actor.organization_id,
                                  case_id=self.case_id, request_id=self.request_id)
        if (not isinstance(record, ServerExecutionRecord) or record.revoked is not False
                or record.owner != (actor.organization_id, actor.user_id, actor.role)
                or record.session_id != session.session_id
                or not isinstance(record.expires_at, (int, float)) or isinstance(record.expires_at, bool)
                or not math.isfinite(record.expires_at) or record.expires_at <= now):
            raise BackendTrustError('Execution owner, expiry or revocation mismatch')
        # Require explicit routing for every strict V9 execution.
        if type(record.conditional_context_required) is not bool:
            raise BackendTrustError(
                "Explicit server conditional policy required"
            )

        context = record.inputs.get("conditional_payroll_context")

        if record.conditional_context_required:
            if not isinstance(context, dict) or not context:
                raise BackendTrustError(
                    "Mandatory server conditional context missing"
                )
        elif context is not None:
            raise BackendTrustError(
                "Unexpected server conditional context"
            )

        from .strict_ds4_conditional_plan import (
            validate_server_conditional_plan,
        )

        validate_server_conditional_plan({
            "expected_ds3_document_ids":
                record.coverage_manifest["expected_ds3_document_ids"],
            "expected_ds5_request_ids":
                record.coverage_manifest["expected_ds5_request_ids"],
            "correlation_manifest": record.correlation_manifest,
            "conditional_context_required":
                record.conditional_context_required,
            "conditional_payroll_context": context,
            "joint_handoff_required":
                record.joint_handoff_required,
        })

        record = deepcopy(record)
        request = record.inputs['request']
        if request['case_id'] != self.case_id or request['request_id'] != self.request_id:
            raise BackendTrustError('Stored execution scope mismatch')
        fingerprint = canonical_fingerprint({
            'inputs': record.inputs, 'coverage': record.coverage_manifest,
            'correlation': record.correlation_manifest,
            'conditional_context_required': record.conditional_context_required,
            'joint_handoff_required': record.joint_handoff_required,
        })
        with self._state_lock:
            if self._fingerprint is not None and fingerprint != self._fingerprint:
                raise BackendTrustError('Server execution changed during use')
            self._fingerprint = fingerprint
        return session, record

    def coverage(self, *, case_id: str, request_id: str) -> dict:
        _, record = self._state(case_id=case_id, request_id=request_id)
        return {'provider_response_version': 'ds4_e2e_manifest_provider.v1',
                'case_id': self.case_id, 'request_id': self.request_id,
                'actor_authenticated': True, 'actor_authorized': True,
                'manifest_current': True, 'manifest': deepcopy(record.coverage_manifest)}

    def review(self, binding: dict) -> dict:
        session, record = self._state()
        if not isinstance(binding, dict):
            raise BackendTrustError('Invalid review binding')
        document = next((d for d in record.inputs['ds3_documents']
                         if d.get('review_scope', {}).get('review_id') == binding.get('review_id')), None)
        if document is None or document.get('review_mode') != 'reviewed':
            raise BackendTrustError('Confirmed server review not found')
        scope = document['review_scope']
        actor = session.actor
        if (scope['organization_id'], scope['user_id'], scope['role']) != record.owner:
            raise BackendTrustError('Review does not belong to current session actor')
        response = document['response']
        document_id = response['document_id']
        originals = convert_ds3_facts_to_v1(response, document['subject_id'],
                                           record.inputs['request']['evidence'], document['document_links'])
        expected = build_review_integrity_binding(
            case_id=self.case_id, request_id=self.request_id,
            review_id=scope['review_id'], organization_id=actor.organization_id,
            user_id=actor.user_id, role=actor.role, document_id=document_id,
            subject_id=document['subject_id'], evidence_id=document['document_links'][document_id],
            ds3_response=response, original_facts=originals,
            confirmed_fact_ids=scope['confirmed_fact_ids'], confirm_document_link=scope['confirm_document_link'])
        if canonical_fingerprint(binding) != canonical_fingerprint(expected):
            raise BackendTrustError('Review differs from original stored response and confirmation')
        return {'verification_version': 'ds4_ds3_review_verification.v1',
                **{k: expected[k] for k in ('case_id', 'request_id', 'review_id', 'organization_id', 'user_id', 'role', 'binding_sha256')},
                'verified': True, 'reviewer_authenticated': True, 'reviewer_authorized': True,
                'session_valid': True, 'replay_policy_satisfied': True}

    def correlation(self, *, case_id: str, request_id: str) -> dict:
        _, record = self._state(case_id=case_id, request_id=request_id)
        inputs = record.inputs
        reference = validate_salary_correlation(
            request=inputs['request'], ds3_documents=inputs['ds3_documents'],
            ds5_exchanges=inputs['ds5_exchanges'], correlation_manifest=record.correlation_manifest)
        return {'provider_response_version': 'ds4_salary_correlation_provider.v1',
                'case_id': self.case_id, 'request_id': self.request_id,
                'actor_authenticated': True, 'actor_authorized': True, 'associations_current': True,
                'correlation_manifest': deepcopy(record.correlation_manifest),
                'expected_correlation_sha256': canonical_fingerprint(reference)}

    def authorize_retrieval(self, *, case_id: str, request_id: str, ds2_request_id: str) -> dict:
        _, record = self._state(case_id=case_id, request_id=request_id)
        if record.inputs['ds2_request']['request_id'] != ds2_request_id:
            raise BackendTrustError('DS2 request not authorized')
        return {'authorization_version': 'ds4_ds2_retrieval_authorization.v1',
                'case_id': self.case_id, 'request_id': self.request_id, 'ds2_request_id': ds2_request_id,
                'actor_authenticated': True, 'actor_authorized': True,
                'authorization_current': True, 'retrieval_scope_authorized': True,
                'expected_ds4_request_sha256': canonical_fingerprint(record.inputs['request']),
                'expected_ds2_request_sha256': canonical_fingerprint(record.inputs['ds2_request'])}

    def retrieve(self, request: dict, *, live: bool) -> dict:
        _, record = self._state()
        if live is not True or canonical_fingerprint(request) != canonical_fingerprint(record.inputs['ds2_request']):
            raise BackendTrustError('Only the independently authorized LIVE request is allowed')
        retrieval = self.retrieval
        if retrieval is None:
            from src.legal_retrieval.contract.handler import handle
            retrieval = handle
        result = retrieval(deepcopy(request), live=True)
        self._state()  # Recheck expiry/revocation before returning data.
        return deepcopy(result)

    def conditional_policy(self, *, case_id: str, request_id: str) -> dict:
        """Resolve the mandatory independent server routing policy."""
        _, record = self._state(
            case_id=case_id, request_id=request_id
        )

        required = record.conditional_context_required

        # Never interpret a missing legacy policy as False.
        if type(required) is not bool:
            raise BackendTrustError(
                "Explicit server conditional policy required"
            )

        return {
            "policy_version": "ds4_conditional_execution_policy.v1",
            "case_id": self.case_id,
            "request_id": self.request_id,
            "actor_authenticated": True,
            "actor_authorized": True,
            "policy_current": True,
            "conditional_context_required": required,
            "expected_request_sha256": canonical_fingerprint(
                record.inputs["request"]
            ),
        }

    def conditional_context(self, *, case_id: str, request_id: str) -> dict:
        """Return independent fingerprints from the server snapshot."""
        _, record = self._state(
            case_id=case_id, request_id=request_id
        )

        if record.conditional_context_required is not True:
            raise BackendTrustError(
                "Conditional execution not authorized"
            )

        inputs = record.inputs
        context = inputs.get("conditional_payroll_context")

        if not isinstance(context, dict) or not context:
            raise BackendTrustError(
                "Mandatory server conditional context missing"
            )

        # Rebuild the normalized salary correlation from server originals.
        reference = validate_salary_correlation(
            request=inputs["request"],
            ds3_documents=inputs["ds3_documents"],
            ds5_exchanges=inputs["ds5_exchanges"],
            correlation_manifest=record.correlation_manifest,
        )

        return {
            "provider_response_version":
                "ds4_conditional_payroll_provider.v1",
            "case_id": self.case_id,
            "request_id": self.request_id,
            "actor_authenticated": True,
            "actor_authorized": True,
            "context_current": True,
            "expected_context_sha256":
                canonical_fingerprint(context),
            "expected_salary_correlation_sha256":
                canonical_fingerprint(reference),
            "expected_request_sha256":
                canonical_fingerprint(inputs["request"]),
        }

    def orchestrator(self) -> StrictDS4E2EOrchestrator:
        return StrictDS4E2EOrchestrator(manifest_provider=self.coverage, review_verifier=self.review,
            correlation_provider=self.correlation, ds2_authorization_provider=self.authorize_retrieval,
            retrieval_provider=self.retrieve,
            conditional_policy_provider=self.conditional_policy,
            conditional_provider=self.conditional_context)

    def run(self, *, live: bool = False) -> dict:
        """Entrée serveur par identifiants ; aucune collection de sources fournie par le client."""
        if not isinstance(live, bool):
            raise BackendTrustError('Explicit execution mode required')
        if not self._run_lock.acquire(blocking=False):
            raise BackendTrustError('Execution already running')
        try:
            _, record = self._state()
            if live in self._results:
                return deepcopy(self._results[live])
            inputs = deepcopy(record.inputs)
            orchestrator = self.orchestrator()
            if live:
                result = orchestrator.run_live(**inputs)
            else:
                inputs.pop('ds2_request', None)
                result = orchestrator.run(**inputs)
            self._state()
            self._results[live] = deepcopy(result)
            return deepcopy(result)
        finally:
            self._run_lock.release()
