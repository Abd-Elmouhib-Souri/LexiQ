"""Raccordement du dossier DS1 confirmé au stockage serveur du parcours strict DS4."""

from copy import deepcopy
import math
from time import time

from .strict_ds4_backend import BackendTrustError, ServerExecutionRecord, validate_authenticated_session
from .strict_ds4_conditional_plan import validate_server_conditional_plan
from src.track_a_legal.v1_e2e_coverage import validate_e2e_coverage
from src.track_a_legal.v1_e2e_salary_correlation import validate_salary_correlation


def validate_preparation_binding(session, authenticated_session):
    """Une revue historique non liée ne peut pas acquérir rétroactivement la confiance."""
    actor = validate_authenticated_session(authenticated_session)
    initial = session.get('preparation_session')
    if initial is None:
        raise BackendTrustError('Authenticated preparation session required; prepare a new review')
    original_actor = validate_authenticated_session(initial)
    if (initial.session_id != authenticated_session.session_id
            or (original_actor.organization_id, original_actor.user_id, original_actor.role)
            != (actor.organization_id, actor.user_id, actor.role)):
        raise BackendTrustError('Preparation session binding mismatch')
    return initial


def register_confirmed_execution(*, session, authenticated_session, review_id, confirmed_fact_ids,
                                 load_plan, load_salary_exchange, execution_store):
    """Utiliser uniquement les originaux de session et des référentiels serveur.

    load_plan reçoit des identifiants seuls et renvoie expected_ds3_document_ids,
    expected_ds5_request_ids et correlation_manifest issus du plan autorisé.
    Le raccordement actuel porte sur l'unique document de la session DS1 ; un plan
    plus large est refusé, jamais réduit implicitement à ce qui est disponible.
    """
    if not callable(load_plan) or not callable(load_salary_exchange):
        raise BackendTrustError('Independent server plan and salary storage required')
    initial = validate_preparation_binding(session, authenticated_session)
    actor = authenticated_session.actor
    if (not isinstance(authenticated_session.expires_at, (int, float))
            or isinstance(authenticated_session.expires_at, bool)
            or not math.isfinite(authenticated_session.expires_at)):
        raise BackendTrustError('Invalid server session expiry')
    now = time()
    created_at = session.get('created_at')
    if (not isinstance(created_at, (int, float)) or isinstance(created_at, bool)
            or not math.isfinite(created_at) or created_at > now):
        raise BackendTrustError('Server review requires a valid Unix creation timestamp')
    expires = min(initial.expires_at, authenticated_session.expires_at, created_at + 1800)
    if expires <= now:
        raise BackendTrustError('Server review expired')
    request = deepcopy(session['request'])
    case_id, request_id = request['case_id'], request['request_id']
    plan = deepcopy(load_plan(organization_id=actor.organization_id, case_id=case_id, request_id=request_id))
    plan = validate_server_conditional_plan(plan)
    response = deepcopy(session['raw_ds3'])
    document_id = response['document_id']
    request['document_facts'] = []
    for original in session['facts']:
        if original['fact_id'] in confirmed_fact_ids:
            fact = deepcopy(original)
            fact['user_confirmed'] = True
            fact['warnings'] = [w for w in fact.get('warnings', []) if w != 'USER_CONFIRMATION_REQUIRED']
            request['document_facts'].append(fact)
    documents = [{
        'response': response, 'subject_id': session['public']['subject_id'],
        'document_links': {document_id: session['evidence_id']}, 'review_mode': 'reviewed',
        'review_scope': {'review_id': review_id, 'organization_id': actor.organization_id,
            'user_id': actor.user_id, 'role': actor.role, 'confirmed_fact_ids': list(confirmed_fact_ids),
            'confirm_document_link': True},
    }]
    exchanges = []
    for identifier in plan['expected_ds5_request_ids']:
        exchange = deepcopy(load_salary_exchange(organization_id=actor.organization_id, case_id=case_id,
                                                  request_id=identifier))
        if not isinstance(exchange, dict) or exchange.get('request', {}).get('request_id') != identifier:
            raise BackendTrustError('Stored salary exchange identity mismatch')
        exchanges.append(exchange)
    coverage = {'manifest_version': 'ds4_e2e_coverage.v1', 'case_id': case_id, 'request_id': request_id,
        'expected_ds3_document_ids': plan['expected_ds3_document_ids'],
        'expected_ds5_request_ids': plan['expected_ds5_request_ids']}
    validate_e2e_coverage(request=request, ds3_documents=documents, ds5_exchanges=exchanges,
                          expected_manifest=coverage)
    validate_salary_correlation(request=request, ds3_documents=documents, ds5_exchanges=exchanges,
                                correlation_manifest=plan['correlation_manifest'])
    # PR89: require explicit confirmation of monetary facts
    # shared by documentary review and salary comparisons.
    if plan.get('joint_handoff_required') is True:
        from src.track_a_legal.v1_conditional_payroll_context import (
            validate_conditional_payroll_context,
        )

        conditional_context = validate_conditional_payroll_context(
            case_id=case_id,
            exchanges=exchanges,
            context=plan['conditional_payroll_context'],
        )

        confirmed_base_facts = [
            fact for fact in request['document_facts']
            if fact.get('field_name') == 'base_salary'
            and fact.get('user_confirmed') is True
            and fact.get('document_id') == document_id
            and fact.get('subject_id') == session['public']['subject_id']
            and fact.get('evidence_id') == session['evidence_id']
            and fact.get('fact_id') in session['selectable']
        ]

        for exchange in exchanges:
            amount = exchange['request']['params'].get(
                'salaire_base_imprime'
            )

            if amount is None:
                continue

            if len(confirmed_base_facts) != 1:
                raise BackendTrustError(
                    'Explicit confirmed base salary fact required'
                )

            fact = confirmed_base_facts[0]
            original = response['result']['fields']['base_salary']

            if (
                original.get('currency') != 'TND'
                or amount != original.get('value')
                or fact.get('value') != original.get('value')
                or not isinstance(fact.get('citation'), dict)
                or fact['citation'].get('citation_id')
                    != original.get('citation_id')
            ):
                raise BackendTrustError(
                    'Confirmed base salary provenance mismatch'
                )

        # P0.3: bind every consumed payroll request to the
        # authenticated preparation, not merely its base salary.
        import json

        def exact_json(value):
            return json.dumps(
                value, sort_keys=True,
                ensure_ascii=False, allow_nan=False
            )

        binding = session.get('strict_payroll_preparation')

        if (
            not isinstance(binding, dict)
            or binding.get('session_id')
                != authenticated_session.session_id
            or not isinstance(binding.get('prepared'), dict)
        ):
            raise BackendTrustError(
                'Authenticated payroll preparation required'
            )

        prepared = binding['prepared']

        if (
            prepared.get('document_snapshot') != response['result']
            or prepared.get('document_citations') != response['citations']
            or prepared.get('document_id') != document_id
            or prepared.get('subject_id') != session['public']['subject_id']
            or prepared.get('evidence_id') != session['evidence_id']
            or prepared.get('case_id') != case_id
        ):
            raise BackendTrustError(
                'Payroll preparation documentary provenance mismatch'
            )

        expected_requests = {
            item['request']['request_id']: item['request']
            for item in prepared['comparisons']
        }

        actual_requests = {
            item['request']['request_id']: item['request']
            for item in exchanges
        }

        if exact_json(expected_requests) != exact_json(actual_requests):
            raise BackendTrustError(
                'Authenticated payroll parameters mismatch'
            )

        # Preserve conditional hypotheses and their original states.
        expected_scenarios = {
            item['request']['request_id']: {
                'scenario_id': item['scenario_id'],
                'parameter_states': item['parameter_states'],
            }
            for item in prepared['comparisons']
        }

        actual_scenarios = {
            item['request_id']: {
                'scenario_id': item['scenario_id'],
                'parameter_states': item['parameter_states'],
            }
            for item in conditional_context['scenarios']
        }

        if exact_json(expected_scenarios) != exact_json(actual_scenarios):
            raise BackendTrustError(
                'Authenticated payroll scenario mismatch'
            )

        for key in (
            'case_id', 'document_id', 'subject_id',
            'evidence_id', 'source_request_id',
            'case_reference_date', 'source_reference',
            'declared_issues',
        ):
            if exact_json(prepared.get(key)) != exact_json(
                conditional_context.get(key)
            ):
                raise BackendTrustError(
                    'Authenticated payroll context mismatch'
                )

    record = ServerExecutionRecord(
        owner=(actor.organization_id, actor.user_id, actor.role), session_id=authenticated_session.session_id,
        expires_at=expires, inputs={'request': request, 'ds2_request': deepcopy(session['legal_request']),
                                  'ds3_documents': documents, 'ds5_exchanges': exchanges,
                                  'conditional_payroll_context': deepcopy(plan['conditional_payroll_context'])},
        coverage_manifest=coverage,
        correlation_manifest=deepcopy(plan['correlation_manifest']),
        conditional_context_required=plan['conditional_context_required'],
        joint_handoff_required=plan.get('joint_handoff_required', False))
    execution_store.save(record)
    return {'case_id': case_id, 'request_id': request_id, 'status': 'registered_for_strict_execution',
            'ds3_document_count': len(documents), 'ds5_exchange_count': len(exchanges)}
