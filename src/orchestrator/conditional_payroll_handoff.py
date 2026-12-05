"""Frontière serveur exigeant les échanges DS5 ET leur contexte conditionnel."""

from copy import deepcopy
from inspect import signature

from .track_b_adapter import report_validator


def validate_conditional_request(request: dict) -> None:
    if not report_validator('request').is_valid(request):
        raise ValueError('Invalid official Track B request')
    # Aucun canal de preuve indépendant du groupe n'est raccordé dans ce parcours.
    # Une annotation, même « confirmed », ne peut donc pas autoriser son emploi.
    if any(p.get('code') == 'prime_transport' and 'groupe' in p
           for p in request['params'].get('primes_imprimees', [])):
        raise ValueError('Transport group requires independently verified provenance; unsupported in this declared-context flow')


def validate_conditional_ds4_handoff(handoff: dict) -> dict:
    """Vérifier le couplage, sans authentifier les déclarations du contexte."""
    if not isinstance(handoff, dict) or set(handoff) != {'ds5_exchanges', 'conditional_payroll_context'}:
        raise ValueError('DS5 exchanges and conditional context must be consumed together')
    context, exchanges = handoff['conditional_payroll_context'], handoff['ds5_exchanges']
    if (not isinstance(context, dict) or context.get('requires_joint_consumption') is not True
            or context.get('association_status') != 'caller_declared'
            or context.get('evaluation_status') != 'pending_verification'
            or context.get('backend_document_association_verified') is not False
            or context.get('use_as_established_legal_fact') is not False
            or context.get('legal_conclusion') is not None or context.get('salary_claim') is not None):
        raise ValueError('Declared context cannot become authenticated legal facts')
    if not isinstance(exchanges, list) or not 1 <= len(exchanges) <= 4:
        raise ValueError('Complete conditional exchanges are required')
    scenarios = context.get('scenarios')
    if not isinstance(scenarios, list) or len(scenarios) != len(exchanges):
        raise ValueError('Every exchange requires its conditional scenario')
    identifiers, scenario_ids = set(), set()
    for exchange, scenario in zip(exchanges, scenarios):
        if not isinstance(exchange, dict) or set(exchange) != {'case_id', 'request', 'response'}:
            raise ValueError('Complete official exchanges are required')
        validate_conditional_request(exchange['request'])
        if not report_validator('response').is_valid(exchange['response']):
            raise ValueError('Invalid official Track B response')
        if not isinstance(scenario, dict):
            raise ValueError('Every exchange requires its conditional scenario')
        assessments = scenario.get('parameter_assessments')
        group_assessment = assessments.get('groupe_transport') if isinstance(assessments, dict) else None
        identifier = exchange['request']['request_id']
        if (identifier in identifiers or exchange['response']['request_id'] != identifier
                or exchange['case_id'] != context.get('case_id')
                or scenario.get('request_id') != identifier
                or not isinstance(scenario.get('scenario_id'), str) or not scenario['scenario_id'].strip()
                or scenario['scenario_id'] in scenario_ids
                or not isinstance(scenario.get('parameter_states'), dict)
                or not isinstance(group_assessment, dict)
                or group_assessment.get('transmitted_to_ds5') is not False):
            raise ValueError('Conditional context does not match the official exchange')
        identifiers.add(identifier)
        scenario_ids.add(scenario['scenario_id'])
    return deepcopy(handoff)


def consume_conditional_ds4_handoff(handoff: dict, *, consumer):
    """Appeler uniquement un consommateur serveur acceptant aussi le contexte.

    Aucun fallback vers un adaptateur ne recevant que ds5_exchanges. Cette
    interface impose le passage conjoint ; DS4 reste responsable de sa lecture
    sémantique et de ses propres vérifications de confiance.
    """
    payload = validate_conditional_ds4_handoff(handoff)
    if not callable(consumer):
        raise ValueError('A server conditional-context consumer is required')
    try:
        signature(consumer).bind(**payload)
    except (TypeError, ValueError):
        raise ValueError('Consumer must accept DS5 exchanges and conditional context together') from None
    return consumer(**payload)
