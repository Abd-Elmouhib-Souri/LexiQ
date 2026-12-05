"""Fournisseurs DS1 réels, sources fictives et vrai moteur DS4 local."""

from copy import deepcopy
from dataclasses import replace

import pytest

from src.orchestrator.models import UserIdentity
from src.orchestrator.strict_ds4_backend import (
    AuthenticatedSession, BackendTrustError, MemoryExecutionStore, ServerExecutionRecord, TrustedDS4Backend,
)
from src.track_a_legal.tests.conftest import valid_ds2_response
from src.track_a_legal.tests.test_v1_e2e_live_pipeline import (
    live_inputs, e2e_inputs, mixed_inputs, multi_reviewed_inputs, multi_context_inputs,
    context_inputs, pipeline_inputs, retrieval_inputs,
)
from src.orchestrator.tests.test_case_integration import setup_flow, prepare


@pytest.fixture
def backend_case(live_inputs):
    inputs, manifest, _, ds2_response = deepcopy(live_inputs)
    reviewed = next(d for d in inputs['ds3_documents'] if d['review_mode'] == 'reviewed')
    scope = reviewed['review_scope']
    actor = UserIdentity(scope['organization_id'], scope['user_id'], scope['role'],
                         frozenset({inputs['request']['case_id']}))
    session = AuthenticatedSession(actor, 'server-session-1', 200.0)
    state = {'session': session, 'authorized': True, 'now': 100.0, 'calls': []}
    record = ServerExecutionRecord(
        (actor.organization_id, actor.user_id, actor.role), session.session_id, 190.0, inputs,
        manifest['manifest'], manifest.correlation_decision['correlation_manifest'],
        conditional_context_required=False)
    store = MemoryExecutionStore()
    store.save(record)

    def authorize(**scope):
        state['calls'].append('authorize')
        return state['authorized']

    def retrieval(request, *, live):
        state['calls'].append('retrieval')
        assert live is True
        assert request == inputs['ds2_request']
        return deepcopy(ds2_response)

    backend = TrustedDS4Backend(case_id=inputs['request']['case_id'], request_id=inputs['request']['request_id'],
        authenticate=lambda: state['session'], authorize=authorize, load_record=store.load,
        retrieval=retrieval, clock=lambda: state['now'])
    return backend, state, store, record


def test_configured_full_pipeline_and_idempotent_replay(backend_case):
    backend, state, _, _ = backend_case
    result = backend.run(live=True)
    assert result['legal_conclusion'] is None
    assert result['lawyer_validated'] is False
    assert result['report_s8']['legal_conclusion'] is None
    assert result['ds2_live_execution_performed'] is False  # Provider invocation is not evidence of a real LIVE run.
    assert result['ds2_retrieval_provider_invoked'] is True
    assert state['calls'].index('authorize') < state['calls'].index('retrieval')
    result['legal_conclusion'] = 'client mutation'
    replay = backend.run(live=True)
    assert replay['legal_conclusion'] is None
    assert state['calls'].count('retrieval') == 1


def test_prepared_pipeline_keeps_salary_sources_without_retrieval(backend_case):
    backend, state, _, _ = backend_case
    result = backend.run()
    assert result['coverage_summary']['ds5_exchange_count'] == 9
    assert result['ds2_live_execution_performed'] is False
    assert 'retrieval' not in state['calls']


@pytest.mark.parametrize('scenario', ['no_session', 'session_expired', 'record_expired', 'foreign_user',
    'foreign_org', 'foreign_role', 'new_session', 'unauthorized', 'truthy_authorization', 'removed_access'])
def test_untrusted_context_never_retrieves(backend_case, scenario):
    backend, state, _, record = backend_case
    session = state['session']
    actor = session.actor
    if scenario == 'no_session':
        state['session'] = None
    elif scenario == 'session_expired':
        state['session'] = replace(session, expires_at=99)
    elif scenario == 'record_expired':
        state['now'] = 195
    elif scenario == 'new_session':
        state['session'] = replace(session, session_id='another-login')
    elif scenario in {'unauthorized', 'truthy_authorization'}:
        state['authorized'] = False if scenario == 'unauthorized' else 1
    else:
        state['session'] = replace(session, actor=UserIdentity(
            'foreign' if scenario == 'foreign_org' else actor.organization_id,
            'foreign' if scenario == 'foreign_user' else actor.user_id,
            'accountant' if scenario == 'foreign_role' else actor.role,
            frozenset() if scenario == 'removed_access' else actor.authorized_card_ids))
    with pytest.raises(BackendTrustError):
        backend.run(live=True)
    assert 'retrieval' not in state['calls']


def test_revocation_is_checked_even_for_cached_result(backend_case):
    backend, _, store, record = backend_case
    backend.run(live=True)
    store.revoke(organization_id=record.owner[0], case_id=backend.case_id, request_id=backend.request_id)
    with pytest.raises(BackendTrustError):
        backend.run(live=True)


@pytest.mark.parametrize('change', ['document', 'salary', 'coverage', 'ds2_request'])
def test_source_mutation_after_server_registration_cannot_change_reference(backend_case, change):
    backend, state, _, record = backend_case
    scope = dict(case_id=backend.case_id, request_id=backend.request_id)
    backend.coverage(**scope)
    changed = deepcopy(record)
    if change == 'document':
        changed.inputs['ds3_documents'][0]['response']['result']['fields']['base_salary']['value'] = '999.000'
    elif change == 'salary':
        changed.inputs['ds5_exchanges'].clear()
    elif change == 'coverage':
        changed.coverage_manifest['expected_ds3_document_ids'].clear()
    else:
        changed.inputs['ds2_request']['query'] = 'Different query'
    backend.load_record = lambda **_: changed
    with pytest.raises(BackendTrustError, match='changed'):
        backend.run(live=True)
    assert 'retrieval' not in state['calls']


@pytest.mark.parametrize('change', ['document', 'salary'])
def test_incoming_collections_cannot_build_their_own_coverage_reference(backend_case, change):
    backend, state, _, record = backend_case
    args = deepcopy(record.inputs)
    args['ds3_documents' if change == 'document' else 'ds5_exchanges'].clear()
    with pytest.raises(ValueError):
        backend.orchestrator().run_live(**args)
    assert 'retrieval' not in state['calls']


@pytest.mark.parametrize('change', ['query', 'reference_date', 'request_id'])
def test_modified_ds2_request_is_not_authorized(backend_case, change):
    backend, state, _, record = backend_case
    args = deepcopy(record.inputs)
    args['ds2_request'][change] = '2020-01-01' if change == 'reference_date' else 'altered'
    with pytest.raises(ValueError):
        backend.orchestrator().run_live(**args)
    assert 'retrieval' not in state['calls']


def test_server_store_is_copied_and_cannot_be_overwritten(backend_case):
    backend, _, store, record = backend_case
    record.inputs['request']['case_id'] = 'mutated-after-save'
    assert backend.coverage(case_id=backend.case_id, request_id=backend.request_id)['case_id'] == backend.case_id
    saved = store.load(organization_id=record.owner[0], case_id=backend.case_id, request_id=backend.request_id)
    with pytest.raises(BackendTrustError, match='already registered'):
        store.save(saved)
    saved.inputs['ds5_exchanges'].clear()
    assert len(store.load(organization_id=record.owner[0], case_id=backend.case_id,
                          request_id=backend.request_id).inputs['ds5_exchanges']) == 9


def test_only_identifiers_can_select_backend_execution(backend_case):
    backend, _, _, record = backend_case
    with pytest.raises(TypeError):
        backend.run(inputs=record.inputs)
    with pytest.raises(BackendTrustError):
        backend.coverage(case_id='foreign', request_id=backend.request_id)


@pytest.mark.parametrize('field', ['confirmed_fact_ids', 'ds3_response_sha256', 'binding_sha256', 'user_id'])
def test_review_verifier_rebuilds_reference_instead_of_echoing_client_digest(backend_case, field):
    from src.track_a_legal.v1_ds3_review_integrity import build_review_integrity_binding
    from src.track_a_legal.tools.ds3_v1_document_facts import convert_ds3_facts_to_v1
    backend, _, _, record = backend_case
    doc = next(d for d in record.inputs['ds3_documents'] if d['review_mode'] == 'reviewed')
    scope, response = doc['review_scope'], doc['response']
    binding = build_review_integrity_binding(
        case_id=backend.case_id, request_id=backend.request_id,
        review_id=scope['review_id'], organization_id=scope['organization_id'], user_id=scope['user_id'], role=scope['role'],
        document_id=response['document_id'], subject_id=doc['subject_id'],
        evidence_id=doc['document_links'][response['document_id']], ds3_response=response,
        original_facts=convert_ds3_facts_to_v1(response, doc['subject_id'], record.inputs['request']['evidence'], doc['document_links']),
        confirmed_fact_ids=scope['confirmed_fact_ids'], confirm_document_link=True)
    assert backend.review(binding) == backend.review(deepcopy(binding))
    binding[field] = ['invented'] if field == 'confirmed_fact_ids' else 'forged'
    with pytest.raises(BackendTrustError):
        backend.review(binding)


def test_revocation_during_retrieval_does_not_expose_the_result(backend_case):
    backend, state, _, _ = backend_case
    original = backend.retrieval

    def revoke_during_call(*args, **kwargs):
        result = original(*args, **kwargs)
        state['authorized'] = False
        return result

    backend.retrieval = revoke_during_call
    with pytest.raises(ValueError):
        backend.run(live=True)
    assert backend._results == {}


def test_simultaneous_run_is_rejected_before_retrieval(backend_case):
    backend, state, _, _ = backend_case
    backend._run_lock.acquire()
    try:
        with pytest.raises(BackendTrustError, match='already running'):
            backend.run(live=True)
    finally:
        backend._run_lock.release()
    assert 'retrieval' not in state['calls']


def test_store_capacity_and_scope_are_enforced(backend_case):
    _, _, _, record = backend_case
    store = MemoryExecutionStore(capacity=1)
    store.save(record)
    other = deepcopy(record)
    other.inputs['request']['request_id'] = 'different'
    with pytest.raises(BackendTrustError, match='full'):
        store.save(other)
    with pytest.raises(BackendTrustError, match='not registered'):
        store.load(organization_id='foreign', case_id=record.inputs['request']['case_id'],
                   request_id=record.inputs['request']['request_id'])


@pytest.fixture
def handoff_case(setup_flow):
    from time import time
    from src.track_b_accounting.contract.handler import handle
    flow, scenario, common, calls = setup_flow
    auth = AuthenticatedSession(common['actor'], 'actual-ds1-review-session', time() + 1800)
    prepared = flow.prepare(**common, subject_id=scenario['subject_id'], evidence_id=scenario['evidence_id'],
                            legal_request=scenario['legal_request'], language='fr', authenticated_session=auth)
    case_id, request_id = prepared['case_id'], prepared['request_id']
    salary_request = {'contract_version': 'track_b.v1', 'request_id': 'server-report-1',
        'operation': 'rapport_conformite', 'lang': 'fr', 'params': {'secteur': 'METALLURGIE_BATIMENT'}}
    exchange = {'case_id': case_id, 'request': salary_request, 'response': handle(salary_request)}
    plan = {'conditional_context_required': False,
        'conditional_payroll_context': None,
        'expected_ds3_document_ids': [prepared['document_id']],
        'expected_ds5_request_ids': ['server-report-1'],
        'correlation_manifest': {'correlation_version': 'ds4_salary_correlation.v1',
            'case_id': case_id, 'request_id': request_id, 'associations': [{
                'ds5_request_id': 'server-report-1', 'association_mode': 'independent_simulation',
                'subject_id': None, 'document_ids': []}]}}
    store = MemoryExecutionStore()
    selected = [f['fact_id'] for f in prepared['facts'] if f['selectable']]
    kwargs = {'authenticated_session': auth, 'context': common['context'], 'repository': common['repository'],
        'review_id': prepared['review_id'], 'confirmed_fact_ids': selected, 'confirm_document_link': True,
        'load_plan': lambda **_: deepcopy(plan), 'load_salary_exchange': lambda **_: deepcopy(exchange),
        'execution_store': store}
    return flow, prepared, kwargs, plan, exchange, calls


def test_real_ds1_review_handoff_executes_actual_ds4_with_actual_ds5(handoff_case):
    flow, prepared, kwargs, _, _, calls = handoff_case
    registration = flow.register_strict_execution(**kwargs)
    assert registration['status'] == 'registered_for_strict_execution'
    assert calls == ['ds3']  # No DS2 lookup during confirmation/registration.
    backend = TrustedDS4Backend(case_id=registration['case_id'], request_id=registration['request_id'],
        authenticate=lambda: kwargs['authenticated_session'], authorize=lambda **_: True,
        load_record=kwargs['execution_store'].load)
    result = backend.run()
    assert result['coverage_summary'] == {'ds3_document_count': 1, 'ds5_exchange_count': 1}
    assert result['business_preflight_context']['confirmed_fact_count'] == len(kwargs['confirmed_fact_ids'])
    assert result['legal_conclusion'] is None and result['report_s8']['lawyer_validated'] is False


@pytest.mark.parametrize('scenario', ['missing_document', 'missing_salary', 'wrong_salary_id', 'wrong_actor',
                                     'unconfirmed', 'unknown_fact'])
def test_handoff_does_not_accept_incomplete_or_unconfirmed_sources(handoff_case, scenario):
    flow, _, kwargs, plan, exchange, calls = handoff_case
    if scenario == 'missing_document':
        plan['expected_ds3_document_ids'].append('other-planned-document')
    elif scenario == 'missing_salary':
        kwargs['load_salary_exchange'] = lambda **_: None
    elif scenario == 'wrong_salary_id':
        exchange['request']['request_id'] = 'foreign'
    elif scenario == 'wrong_actor':
        auth = kwargs['authenticated_session']
        kwargs['authenticated_session'] = replace(auth, actor=replace(auth.actor, user_id='foreign'))
    elif scenario == 'unconfirmed':
        kwargs['confirm_document_link'] = False
    else:
        kwargs['confirmed_fact_ids'] = ['invented']
    with pytest.raises(ValueError):
        flow.register_strict_execution(**kwargs)
    assert calls == ['ds3']


def test_ds3_case_id_is_supplied_from_authorized_case_context(setup_flow):
    flow, _, common, _ = setup_flow
    original = flow.ds3
    seen = []

    def capture(request):
        seen.append(deepcopy(request))
        return original(request)

    flow.ds3 = capture
    prepared = prepare(setup_flow)
    assert seen[0]['case_id'] == prepared['case_id'] == common['context'].card_id


@pytest.mark.parametrize('case_id', [None, 'foreign'])
def test_ds3_missing_or_foreign_case_id_is_rejected_before_confirmation(setup_flow, case_id):
    from src.orchestrator.case_integration import CaseWorkflowError
    flow, _, _, calls = setup_flow
    original = flow.ds3

    def alter(request):
        response = original(request)
        response['case_id'] = case_id
        return response

    flow.ds3 = alter
    with pytest.raises(CaseWorkflowError, match='DS3_PROVENANCE_MISMATCH'):
        prepare(setup_flow)
    assert calls == ['ds3']


@pytest.mark.parametrize('expired', ['session', 'execution', None])
def test_default_clock_uses_unix_expiry_from_middleware(backend_case, expired):
    from time import time
    backend, state, _, record = backend_case
    now = time()
    session = replace(state['session'], expires_at=now - 60 if expired == 'session' else now + 600)
    stored = replace(record, expires_at=now - 60 if expired == 'execution' else now + 600)
    real_clock_backend = TrustedDS4Backend(
        case_id=backend.case_id, request_id=backend.request_id,
        authenticate=lambda: session, authorize=lambda **_: True,
        load_record=lambda **_: stored)
    if expired:
        with pytest.raises(BackendTrustError):
            real_clock_backend.coverage(case_id=backend.case_id, request_id=backend.request_id)
    else:
        assert real_clock_backend.coverage(case_id=backend.case_id, request_id=backend.request_id)['actor_authenticated'] is True
    assert 'retrieval' not in state['calls']


def test_revoking_unknown_execution_raises_controlled_trust_error():
    with pytest.raises(BackendTrustError, match='not registered'):
        MemoryExecutionStore().revoke(organization_id='org', case_id='case', request_id='unknown')


def test_handoff_rejects_expired_unix_session_before_loading_plan(handoff_case):
    from time import time
    flow, _, kwargs, _, _, _ = handoff_case
    kwargs['authenticated_session'] = replace(kwargs['authenticated_session'], expires_at=time() - 60)
    kwargs['load_plan'] = lambda **_: pytest.fail('Expired session must not load the execution plan')
    with pytest.raises(BackendTrustError, match='expired'):
        flow.register_strict_execution(**kwargs)


@pytest.mark.parametrize('created_at', [None, float('nan'), True, 'yesterday'])
def test_handoff_requires_explicit_unix_review_timestamp(handoff_case, created_at):
    flow, prepared, kwargs, _, _, _ = handoff_case
    flow._sessions[prepared['review_id']]['created_at'] = created_at
    with pytest.raises(BackendTrustError, match='Unix creation timestamp'):
        flow.register_strict_execution(**kwargs)


@pytest.mark.parametrize('limit', ['session', 'review', 'expired_review'])
def test_handoff_expiry_is_bounded_by_session_and_review_unix_times(handoff_case, limit):
    from time import time
    flow, prepared, kwargs, _, _, _ = handoff_case
    now = time()
    created = now - (1801 if limit == 'expired_review' else 300)
    flow._sessions[prepared['review_id']]['created_at'] = created
    expiry = now + (60 if limit == 'session' else 3600)
    kwargs['authenticated_session'] = replace(kwargs['authenticated_session'], expires_at=expiry)
    if limit == 'expired_review':
        with pytest.raises(BackendTrustError, match='expired'):
            flow.register_strict_execution(**kwargs)
        return
    registration = flow.register_strict_execution(**kwargs)
    record = kwargs['execution_store'].load(organization_id=kwargs['authenticated_session'].actor.organization_id,
        case_id=registration['case_id'], request_id=registration['request_id'])
    assert record.expires_at == min(expiry, created + 1800)


def test_same_actor_cannot_register_with_a_different_middleware_session(handoff_case):
    flow, _, kwargs, _, _, calls = handoff_case
    kwargs['authenticated_session'] = replace(kwargs['authenticated_session'], session_id='different-session-same-actor')
    kwargs['load_plan'] = lambda **_: pytest.fail('Different session must not load the plan')
    with pytest.raises(BackendTrustError, match='Preparation session binding mismatch'):
        flow.register_strict_execution(**kwargs)
    assert calls == ['ds3']


def test_lower_level_handoff_also_rejects_a_different_preparation_session(handoff_case):
    from src.orchestrator.strict_ds4_handoff import register_confirmed_execution
    flow, prepared, kwargs, _, _, _ = handoff_case
    kwargs = {key: value for key, value in kwargs.items() if key not in {'context', 'repository', 'confirm_document_link'}}
    kwargs['authenticated_session'] = replace(kwargs['authenticated_session'], session_id='another-session')
    kwargs['load_plan'] = lambda **_: pytest.fail('No alternate registration path may bypass the binding')
    with pytest.raises(BackendTrustError, match='Preparation session binding mismatch'):
        register_confirmed_execution(session=deepcopy(flow._sessions[prepared['review_id']]), **kwargs)


def test_legacy_review_cannot_be_upgraded_to_an_authenticated_strict_review(handoff_case, setup_flow):
    flow, _, kwargs, _, _, _ = handoff_case
    legacy = prepare(setup_flow)
    assert flow._sessions[legacy['review_id']]['preparation_session'] is None
    kwargs['review_id'] = legacy['review_id']
    kwargs['confirmed_fact_ids'] = [f['fact_id'] for f in legacy['facts'] if f['selectable']]
    kwargs['load_plan'] = lambda **_: pytest.fail('Legacy review must not load a strict plan')
    with pytest.raises(BackendTrustError, match='Authenticated preparation session required'):
        flow.register_strict_execution(**kwargs)


@pytest.mark.parametrize('invalid', ['expired', 'blank_id', 'foreign_actor', 'client_dict'])
def test_invalid_authenticated_preparation_is_refused_before_ds3(setup_flow, invalid):
    from time import time
    flow, scenario, common, calls = setup_flow
    auth = AuthenticatedSession(common['actor'], 'middleware-session', time() + 600)
    if invalid == 'expired':
        auth = replace(auth, expires_at=time() - 1)
    elif invalid == 'blank_id':
        auth = replace(auth, session_id='')
    elif invalid == 'foreign_actor':
        auth = replace(auth, actor=replace(auth.actor, user_id='another-user'))
    else:
        auth = {'actor': common['actor'], 'session_id': 'client-supplied', 'expires_at': time() + 600}
    with pytest.raises(BackendTrustError):
        flow.prepare(**common, subject_id=scenario['subject_id'], evidence_id=scenario['evidence_id'],
                     legal_request=scenario['legal_request'], language='fr', authenticated_session=auth)
    assert calls == []
    assert flow._sessions == {}


def test_expiration_during_ds3_prevents_creating_an_authenticated_review(setup_flow, monkeypatch):
    from time import time
    from src.orchestrator import strict_ds4_backend
    flow, scenario, common, calls = setup_flow
    auth = AuthenticatedSession(common['actor'], 'short-lived-session', time() + 60)
    original = flow.ds3

    def expire_during_extraction(request):
        result = original(request)
        monkeypatch.setattr(strict_ds4_backend, 'time', lambda: auth.expires_at + 1)
        return result

    flow.ds3 = expire_during_extraction
    with pytest.raises(BackendTrustError, match='unexpired'):
        flow.prepare(**common, subject_id=scenario['subject_id'], evidence_id=scenario['evidence_id'],
                     legal_request=scenario['legal_request'], language='fr', authenticated_session=auth)
    assert calls == ['ds3'] and flow._sessions == {}


def test_original_session_expiry_cannot_be_extended_at_registration(handoff_case):
    flow, prepared, kwargs, _, _, _ = handoff_case
    initial = flow._sessions[prepared['review_id']]['preparation_session']
    kwargs['authenticated_session'] = replace(initial, expires_at=initial.expires_at + 3600)
    result = flow.register_strict_execution(**kwargs)
    stored = kwargs['execution_store'].load(organization_id=initial.actor.organization_id,
        case_id=result['case_id'], request_id=result['request_id'])
    assert stored.expires_at == initial.expires_at
    assert stored.session_id == initial.session_id
    assert 'session_id' not in prepared and 'preparation_session' not in prepared


@pytest.mark.parametrize('binding', ['absent', 'client_dict'])
def test_missing_or_untyped_initial_binding_is_not_a_strict_review(handoff_case, binding):
    flow, prepared, kwargs, _, _, _ = handoff_case
    session = flow._sessions[prepared['review_id']]
    if binding == 'absent':
        del session['preparation_session']
    else:
        session['preparation_session'] = {'session_id': kwargs['authenticated_session'].session_id}
    kwargs['load_plan'] = lambda **_: pytest.fail('Unauthenticated initial binding must block the plan')
    with pytest.raises(BackendTrustError):
        flow.register_strict_execution(**kwargs)


@pytest.mark.parametrize('now', [None, True, float('nan'), float('inf'), 'now'])
def test_central_session_validation_preserves_invalid_clock_rejection(backend_case, now):
    backend, _, _, _ = backend_case
    backend.clock = lambda: now
    with pytest.raises(BackendTrustError, match='Invalid server clock'):
        backend.coverage(case_id=backend.case_id, request_id=backend.request_id)


@pytest.mark.parametrize("scenario", [
    "missing_policy",
    "missing_context_field",
    "invalid_policy",
    "required_without_context",
    "unauthorized_context",
])
def test_v9_handoff_rejects_invalid_conditional_plan(
    handoff_case,
    scenario,
):
    """Reject invalid routing before loading DS5 or saving a record."""
    flow, _, kwargs, plan, _, calls = handoff_case

    if scenario == "missing_policy":
        del plan["conditional_context_required"]

    elif scenario == "missing_context_field":
        del plan["conditional_payroll_context"]

    elif scenario == "invalid_policy":
        plan["conditional_context_required"] = "false"

    elif scenario == "required_without_context":
        plan["conditional_context_required"] = True

    elif scenario == "unauthorized_context":
        plan["conditional_payroll_context"] = {
            "injected": True
        }

    # Aucun chargement salarial ne doit suivre un plan invalide.
    kwargs["load_salary_exchange"] = lambda **_: pytest.fail(
        "Invalid conditional plan must not load DS5"
    )

    # Aucun snapshot invalide ne doit etre enregistre.
    kwargs["execution_store"].save = lambda *_: pytest.fail(
        "Invalid conditional plan must not save an execution"
    )

    with pytest.raises(BackendTrustError):
        flow.register_strict_execution(**kwargs)

    assert calls == ["ds3"]


@pytest.mark.parametrize("required", [False, True])
def test_v9_handoff_preserves_server_conditional_policy(
    handoff_case,
    required,
):
    """Qualify routing persistence, not legal context authenticity."""
    flow, _, kwargs, plan, _, _ = handoff_case

    plan["conditional_context_required"] = required

    # Contexte minimal synthetique pour tester uniquement le stockage.
    context = (
        {"case_id": plan["correlation_manifest"]["case_id"]}
        if required else None
    )

    plan["conditional_payroll_context"] = deepcopy(context)

    before = deepcopy(plan)

    registration = flow.register_strict_execution(**kwargs)

    assert registration["status"] == (
        "registered_for_strict_execution"
    )

    record = kwargs["execution_store"].load(
        organization_id=(
            kwargs["authenticated_session"].actor.organization_id
        ),
        case_id=registration["case_id"],
        request_id=registration["request_id"],
    )

    assert record.conditional_context_required is required

    assert record.inputs["conditional_payroll_context"] == context

    # Verifier que le plan serveur original reste intact.
    assert plan == before

    # Verifier que le contexte interne ne figure pas dans le retour public.
    assert "conditional_payroll_context" not in registration
    assert "session_id" not in registration

    # Verifier l isolation du snapshot contre les mutations ulterieures.
    plan["conditional_context_required"] = not required

    if required:
        plan["conditional_payroll_context"]["case_id"] = "ALTERED"

    saved = kwargs["execution_store"].load(
        organization_id=record.owner[0],
        case_id=registration["case_id"],
        request_id=registration["request_id"],
    )

    assert saved.conditional_context_required is required
    assert saved.inputs["conditional_payroll_context"] == context
