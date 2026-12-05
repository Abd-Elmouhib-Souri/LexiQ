"""Préparation DS1 de comparaisons conditionnelles, hors du contrat officiel DS4.

Aucun appel à DS4 ou DS5 ici. Les réponses éventuellement jointes sont validées
sur leur schéma et request_id, sans revendiquer une provenance LIVE.
"""

from copy import deepcopy
from collections.abc import Mapping
import math
from uuid import uuid4

from src.document_intelligence.contract.v2.models import DS3Response
from .document_conformity import confirmed_document_params, cited_value_usable, prime_choices, matching_employee_profiles
from .track_b_adapter import report_validator
from .conditional_payroll_handoff import validate_conditional_request, validate_conditional_ds4_handoff


def _annotation(item: Mapping) -> dict:
    if not isinstance(item, Mapping) or set(item) != {'value', 'status', 'origin', 'reference'}:
        raise ValueError('Each parameter needs value, status, origin and reference')
    if item['status'] not in {'confirmed', 'hypothesis', 'unknown'} or item['origin'] not in {'carte', 'utilisateur'}:
        raise ValueError('Invalid parameter state or origin')
    if not isinstance(item['reference'], str) or not item['reference'].strip():
        raise ValueError('Parameter reference is required')
    if item['status'] == 'unknown' and item['value'] is not None:
        raise ValueError('Unknown parameter must have a null value')
    if item['status'] != 'unknown' and item['value'] is None:
        raise ValueError('Known or hypothetical parameter needs an explicit value')
    if not isinstance(item['value'], (str, int, float, type(None))) or isinstance(item['value'], bool):
        raise ValueError('Invalid parameter value')
    if isinstance(item['value'], float) and not math.isfinite(item['value']):
        raise ValueError('Non-finite parameter value')
    return deepcopy(dict(item))


def prepare_conditional_payroll(*, ds3_response: dict, expected_request_id: str, case_id: str, document_id: str,
                                subject_id: str, subject_name: str, evidence_id: str, confirmed_fields: list[str],
                                parameters: dict, scenarios: list[dict], language: str,
                                prime_selections: list[dict] | None = None,
                                declared_issues: list[str] | None = None) -> dict:
    """Entrée backend uniquement ; l'appelant vérifie l'acteur et les liens du dossier."""
    DS3Response.model_validate(ds3_response)
    if ds3_response.get('status') != 'ok' or ds3_response.get('mode') != 'live' or ds3_response.get('request_id') != expected_request_id or ds3_response.get('card_id') != case_id or ds3_response.get('case_id') != case_id or ds3_response.get('document_id') != document_id:
        raise ValueError('Live DS3 response must belong to this case document')
    if language not in {'fr', 'ar'}:
        raise ValueError('Invalid language')
    if not isinstance(parameters, dict) or set(parameters) - {'secteur', 'anciennete_annees', 'groupe_transport', 'regime_conventionnel'} or 'secteur' not in parameters:
        raise ValueError('Only explicit contextual parameters are accepted')
    annotations = {name: _annotation(value) for name, value in parameters.items()}
    if not isinstance(annotations['secteur']['value'], str) or not annotations['secteur']['value'].strip():
        raise ValueError('An explicit technical sector is required, possibly hypothetical')
    group_value = annotations.get('groupe_transport', {}).get('value')
    if group_value is not None and (not isinstance(group_value, str) or not group_value.strip()):
        raise ValueError('A group must be explicitly named or unknown')
    regime_value = annotations.get('regime_conventionnel', {}).get('value')
    if regime_value is not None and (not isinstance(regime_value, int) or not 1 <= regime_value <= 168):
        raise ValueError('A conventional weekly regime must be an integer or unknown')
    if not isinstance(scenarios, list) or not 1 <= len(scenarios) <= 4:
        raise ValueError('Supply one to four independent scenarios')
    if not isinstance(confirmed_fields, list) or not all(isinstance(n, str) for n in confirmed_fields) or len(set(confirmed_fields)) != len(confirmed_fields):
        raise ValueError('Explicit field confirmation is required')
    analysis = ds3_response['result']
    review = {'fields': analysis['fields'], 'citations': ds3_response['citations'],
              'pay_lines': analysis.get('pay_lines', []), 'document_id': document_id,
              'confirmed_fields': set(confirmed_fields)}
    for name in confirmed_fields:
        field = analysis['fields'].get(name)
        if not isinstance(field, Mapping) or not cited_value_usable(field, review, amount=name == 'base_salary'):
            raise ValueError('A null, weak or uncited field cannot be confirmed')
    if not matching_employee_profiles(review, {'employees': [{'name': subject_name}]}):
        raise ValueError('DOCUMENT_SUBJECT_IDENTITY_MISMATCH')
    base = confirmed_document_params(review)
    documentary_base = deepcopy(base)
    if 'anciennete_annees' in annotations:
        proposed = annotations['anciennete_annees']['value']
        if base['anciennete_annees'] is not None and proposed != base['anciennete_annees']:
            raise ValueError('Document-derived seniority cannot be overridden')
        if proposed is not None and (not isinstance(proposed, (int, float)) or proposed < 0):
            raise ValueError('Invalid declared seniority')
        if base['anciennete_annees'] is None:
            base['anciennete_annees'] = proposed
    primes = []
    if prime_selections is not None and not isinstance(prime_selections, list):
        raise ValueError('Prime selections must be an explicit list')
    seen_lines = set()
    choices = prime_choices(review)
    if any(not choice['selectable'] for choice in choices):
        raise ValueError('UNREADABLE_PRIME_LINES')
    for selection in prime_selections or []:
        if not isinstance(selection, dict) or set(selection) != {'index', 'code'}:
            raise ValueError('Only prime index and explicitly confirmed code are accepted')
        index = selection['index']
        if not isinstance(index, int) or isinstance(index, bool) or index in seen_lines or not 0 <= index < len(choices) or not choices[index]['selectable']:
            raise ValueError('Invalid or unusable prime')
        seen_lines.add(index)
        primes.append({'code': selection['code'], 'montant': choices[index]['amount']})
    if seen_lines != set(range(len(choices))):
        raise ValueError('INCOMPLETE_PRIME_MAPPING')
    comparisons = []
    seen = set()
    for scenario in scenarios:
        if not isinstance(scenario, dict) or set(scenario) != {'scenario_id', 'population'}:
            raise ValueError('Scenario must only identify a population hypothesis')
        identifier = scenario['scenario_id']
        if not isinstance(identifier, str) or not identifier.strip() or identifier in seen:
            raise ValueError('Scenario identifiers must be unique')
        seen.add(identifier)
        population = _annotation(scenario['population'])
        params = deepcopy(base)
        params.update(secteur=annotations['secteur']['value'], population=population['value'],
                      documents_fournis=['fiche_de_paie'], primes_imprimees=deepcopy(primes),
                      origines={'secteur': annotations['secteur']['origin'], 'population': population['origin']})
        if 'anciennete_annees' in annotations and base['anciennete_annees'] is not None:
            params['origines']['anciennete_annees'] = 'fiche' if documentary_base['anciennete_annees'] is not None else annotations['anciennete_annees']['origin']
        # Le groupe déclaré reste exclusivement dans parameter_states. Même
        # « confirmed » n'est pas une vérification documentaire indépendante.
        # Le régime conventionnel supposé reste un contexte : le régime lu
        # dans la fiche ne peut jamais être remplacé par 42 ou par un défaut.
        request = {'contract_version': 'track_b.v1', 'request_id': f'conditional-{uuid4()}',
                   'operation': 'rapport_conformite', 'lang': language, 'params': params}
        validate_conditional_request(request)
        comparisons.append({'scenario_id': identifier, 'conditional': True,
                            'parameter_states': {**deepcopy(annotations), 'population': population},
                            'request': request, 'response': None})
    issues = declared_issues or []
    if not isinstance(issues, list) or not all(isinstance(i, str) and i.strip() for i in issues):
        raise ValueError('Declared issues must be explicit text entries')
    return {'contract_version': 'ds1.conditional_payroll.v0', 'case_id': case_id,
            'source_request_id': ds3_response['request_id'],
            'document_id': document_id, 'subject_id': subject_id, 'evidence_id': evidence_id,
            'status': 'prepared', 'document_snapshot': deepcopy(analysis),
            'document_parameters': documentary_base,
            'document_citations': deepcopy(ds3_response['citations']),
            'confirmed_document_fields': list(confirmed_fields), 'comparisons': comparisons,
            'declared_issues': deepcopy(issues), 'legal_conclusion': None, 'salary_claim': None,
            'context_parameter_provenance': 'caller_declarations_not_legal_validation',
            'use_as_established_legal_fact': False,
            'unit_conversion_performed': False,
            'ds4_handoff': {'status': 'awaiting_contract_agreement', 'official_payload_modified': False}}


def attach_conditional_responses(prepared: dict, responses: list[dict]) -> dict:
    """Valider des réponses fournies côté backend, sans exécuter de spécialiste."""
    result = deepcopy(prepared)
    if result.get('contract_version') != 'ds1.conditional_payroll.v0' or result.get('status') != 'prepared':
        raise ValueError('A prepared DS1 bundle is required')
    if result.get('legal_conclusion') is not None or result.get('salary_claim') is not None or result.get('use_as_established_legal_fact') is not False:
        raise ValueError('Conditional results cannot become legal conclusions or salary claims')
    if not isinstance(responses, list) or len(responses) != len(result['comparisons']):
        raise ValueError('Exactly one response per prepared request is required')
    by_id = {}
    for response in responses:
        if not report_validator('response').is_valid(response) or response['request_id'] in by_id:
            raise ValueError('Invalid or duplicate Track B response')
        by_id[response['request_id']] = response
    request_ids = set()
    for comparison in result['comparisons']:
        validate_conditional_request(comparison['request'])
        identifier = comparison['request']['request_id']
        if identifier in request_ids:
            raise ValueError('Prepared request identifiers must be unique')
        request_ids.add(identifier)
        response = by_id.get(comparison['request']['request_id'])
        if response is None:
            raise ValueError('Track B response does not match the prepared request')
        comparison['response'] = deepcopy(response)
        comparison['response_validation'] = 'schema_and_request_id_only'
        comparison['report_reservations'] = _report_reservations(response)
    result['status'] = 'responses_attached_conditionally'
    result['unit_conversion_performed'] = False
    result['ds4_handoff'] = {'status': 'awaiting_contract_agreement', 'official_payload_modified': False}
    return result


def _report_reservations(response: dict) -> list[dict]:
    """Prudence DS1 complémentaire, sans réinterpréter les résultats DS5."""
    lines = (response.get('rapport') or {}).get('lignes', [])
    reservations = []
    if any(line.get('rubrique') == 'salaire_base' and line.get('montant_convention') is not None for line in lines):
        reservations.append({
            'code': 'GRID_APPLICABILITY_UNVERIFIED',
            'message_fr': "Comparaison avec une grille disponible dans le corpus ; son applicabilité juridique à la date demandée n'est pas confirmée. La dernière grille disponible ne constitue pas une preuve d'applicabilité.",
            'message_ar': 'المقارنة مع جدول أجور متاح في المدونة؛ لم يتم تأكيد انطباقه القانوني في التاريخ المطلوب. آخر جدول متاح لا يثبت انطباقه.',
            'reference': 'docs/LIMITES_TRACK_B.md §9 ; D6',
            'origin': 'ds1_server_policy',
            'status': 'pending_verification',
        })
    if any(line.get('rubrique') == 'smig' and line.get('montant_convention') is not None for line in lines):
        reservations.append({
            'code': 'SMIG_SUBSEQUENT_REVALUATIONS_UNVERIFIED',
            'message_fr': "Le référentiel SMIG du corpus repose sur le décret n° 769 de 2022 ; les revalorisations postérieures ne sont pas vérifiées par Track B. Le montant retourné ne certifie pas le SMIG juridiquement applicable à la date demandée.",
            'message_ar': 'مرجع الأجر الأدنى المضمون في المدونة هو الأمر عدد 769 لسنة 2022؛ لا يتحقق Track B من الزيادات اللاحقة. المبلغ المرجع لا يثبت الأجر الأدنى المنطبق قانونا في التاريخ المطلوب.',
            'reference': 'docs/LIMITES_TRACK_B.md §8 ; D2/D6',
            'origin': 'ds1_server_policy',
            'status': 'pending_verification',
        })
    return reservations


def build_conditional_report_presentation(comparison: dict, *, language: str) -> str:
    """Texte complémentaire FR/AR ; le rapport officiel reste intégral et intact."""
    if language not in {'fr', 'ar'}:
        raise ValueError('Invalid language')
    validate_conditional_request(comparison.get('request', {}))
    response = comparison.get('response')
    if not isinstance(response, dict) or not report_validator('response').is_valid(response):
        raise ValueError('An official Track B response is required')
    if response['request_id'] != comparison.get('request', {}).get('request_id'):
        raise ValueError('Track B response does not match the prepared request')
    heading = ('Comparaison conditionnelle - réserves complémentaires DS1 :'
               if language == 'fr' else 'مقارنة مشروطة - تحفظات إضافية من DS1:')
    notes = _report_reservations(response)
    if comparison.get('parameter_states', {}).get('groupe_transport', {}).get('value') is not None:
        notes.append({'message_fr': "Le groupe de transport proposé reste une déclaration sans provenance indépendamment vérifiée. Il n'est pas utilisé par DS5 ; la classification reste à vérifier.",
                      'message_ar': 'مجموعة النقل المقترحة مجرد تصريح دون مصدر تم التحقق منه بصورة مستقلة. لا يستعملها DS5؛ يبقى التصنيف بحاجة إلى تحقق.'})
    official = response.get('texte_' + language)
    if not isinstance(official, str):
        detail = response.get('refus') or response.get('erreur') or {}
        official = detail.get('message_' + language, '')
    if not notes:
        return official
    return heading + '\n' + '\n'.join('- ' + note['message_' + language] for note in notes) + '\n\n' + official


def build_conditional_ds4_handoff(bundle: dict) -> dict:
    """Proposition backend minimisée ; aucune association authentifiée revendiquée."""
    if bundle.get('status') != 'responses_attached_conditionally':
        raise ValueError('Complete DS5 exchanges are required')
    # Revalider les paires sans modifier leurs objets officiels.
    prepared = deepcopy(bundle)
    prepared['status'] = 'prepared'
    checked = attach_conditional_responses(prepared, [c['response'] for c in bundle['comparisons']])
    for comparison in checked['comparisons']:
        validate_conditional_request(comparison['request'])
    context = {key: deepcopy(checked.get(key)) for key in (
        'case_id', 'document_id', 'subject_id', 'evidence_id', 'source_request_id',
        'case_reference_date', 'source_reference', 'declared_issues')}
    context.update(source_bundle_version=checked['contract_version'], requires_joint_consumption=True,
                   association_status='caller_declared', evaluation_status='pending_verification',
                   backend_document_association_verified=False,
                   legal_conclusion=None, salary_claim=None, use_as_established_legal_fact=False,
                   unit_conversion_performed=False,
                   scenarios=[{'scenario_id': c['scenario_id'], 'request_id': c['request']['request_id'],
                               'parameter_states': deepcopy(c['parameter_states']),
                               'parameter_assessments': {'groupe_transport': {
                                   'transmitted_to_ds5': False, 'verification_status': 'not_independently_verified',
                                   'reason': 'CALLER_DECLARATION_IS_NOT_AUTHENTICATED_CONFIRMATION'}},
                               'report_reservations': deepcopy(c['report_reservations'])}
                              for c in checked['comparisons']],
                   documentary_provenance=[{'citation_id': c['citation_id'],
                                            'document_id': c['document_id'], 'page': c['page']}
                                           for c in checked['document_citations']])
    return validate_conditional_ds4_handoff({'ds5_exchanges': [{'case_id': checked['case_id'], 'request': deepcopy(c['request']),
                              'response': deepcopy(c['response'])} for c in checked['comparisons']],
            'conditional_payroll_context': context})
