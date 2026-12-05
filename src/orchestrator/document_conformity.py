"""Mapper les faits DS3 confirmés vers le rapport DS5, sans correction des valeurs."""

from __future__ import annotations

from collections.abc import Mapping
import math
import re
import unicodedata

from .seniority import calculate_seniority_years, SeniorityError

FIELD_NAMES = {'period_start': 'date', 'hire_date': 'anciennete_annees',
               'category': 'categorie', 'grade': 'degre', 'sub_category': 'sous_categorie',
               'work_hours_regime': 'regime_heures', 'pay_mode': 'mode_paie',
               'base_salary': 'salaire_base_imprime'}
DOCUMENT_TYPES = {'fiche_de_paie': 'fiche_de_paie', 'contrat_travail': 'contrat_de_travail',
                  'contrat_de_travail': 'contrat_de_travail',
                  'attestation_classification': 'attestation_classification',
                  'attestation_employeur_prime': 'attestation_employeur_prime'}


def cited_value_usable(field: Mapping, review: Mapping, *, amount: bool = False) -> bool:
    value, confidence = field.get('value'), field.get('confidence')
    if value is None or field.get('unreadable_reason') is not None or not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
        return False
    if not math.isfinite(confidence) or not 0.9 <= confidence <= 1:
        return False
    if amount and (not isinstance(value, str) or not re.fullmatch(r'\d+\.\d{3}', value)):
        return False
    return any(c.get('citation_id') == field.get('citation_id')
               and c.get('document_id') == review['document_id']
               and isinstance(c.get('excerpt'), str) and c['excerpt'].strip()
               and isinstance(c.get('page'), int) and not isinstance(c['page'], bool) and c['page'] >= 1
               for c in review['citations'])


def prime_choices(review: Mapping) -> list[dict]:
    choices = []
    for index, line in enumerate(review.get('pay_lines', [])):
        field = {**line, 'value': line.get('amount')}
        citation = next((c for c in review['citations'] if c.get('citation_id') == line.get('citation_id')), None)
        choices.append({'index': index, 'label': line.get('label'), 'amount': line.get('amount'),
                        'confidence': line.get('confidence'), 'citation': citation,
                        'selectable': cited_value_usable(field, review, amount=True)})
    return choices


class ReportInputError(ValueError):
    """Blocage de complétude ou d'identité avant tout appel DS5."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def matching_employee_profiles(review: Mapping, card: Mapping) -> list[dict]:
    field = review['fields'].get('employee_name', {})
    if ('employee_name' not in review['confirmed_fields']
            or not cited_value_usable(field, review) or not isinstance(field.get('value'), str)):
        return []

    def normalized(value: object) -> str:
        return ' '.join(unicodedata.normalize('NFKC', value).casefold().split()) if isinstance(value, str) else ''

    name = normalized(field['value'])
    return [employee for employee in card.get('employees', [])
            if name and normalized(employee.get('name')) == name]


def build_report_params(review: Mapping, card: Mapping, user: Mapping, documents: list[str]) -> dict:
    if set(user) - {'employee_id', 'population', 'primes'}:
        raise ValueError('Unexpected report input')
    if any(key in user and not isinstance(user[key], str) for key in ('employee_id', 'population')):
        raise ValueError('Invalid profile selection')
    profile = {}
    if user.get('employee_id'):
        employee = next((e for e in card.get('employees', []) if e.get('employee_id') == user['employee_id']), None)
        if employee is None:
            raise ValueError('Employee is not on the active card')
        if employee not in matching_employee_profiles(review, card):
            raise ReportInputError('EMPLOYEE_NAME_MISMATCH')
        profile = employee.get('track_b_profile', {})
    if review.get('complete') is not True:
        raise ReportInputError('INCOMPLETE_DS3_READING')
    defaults = card.get('track_b_defaults', {})
    sector = profile.get('secteur') or defaults.get('secteur')
    if not isinstance(sector, str) or not sector.strip():
        raise ValueError('Card sector is required')
    params = {'secteur': sector, 'origines': {'secteur': 'carte'}, 'documents_fournis': sorted(set(documents)),
              'champs_illisibles': {}}
    population = user.get('population') or profile.get('population')
    if population:
        if not isinstance(population, str):
            raise ValueError('Invalid population')
        params['population'] = population
        params['origines']['population'] = 'utilisateur' if user.get('population') else 'carte'
    params.update(confirmed_document_params(review))
    primes = user.get('primes', [])
    if not isinstance(primes, list):
        raise ValueError('Invalid prime selection')
    params['primes_imprimees'] = []
    seen = set()
    choices = prime_choices(review)
    if any(not choice['selectable'] for choice in choices):
        raise ReportInputError('UNREADABLE_PRIME_LINES')
    for prime in primes:
        if not isinstance(prime, dict) or set(prime) - {'index', 'code', 'groupe', 'transport_assure', 'variante'}:
            raise ValueError('Unexpected prime input')
        index = prime.get('index')
        if not isinstance(index, int) or isinstance(index, bool) or index in seen or not 0 <= index < len(choices):
            raise ValueError('Invalid prime index')
        if not choices[index]['selectable'] or not isinstance(prime.get('code'), str) or not prime['code'].strip():
            raise ValueError('Unconfirmed or unreadable prime')
        seen.add(index)
        entry = {key: value for key, value in prime.items() if key != 'index'}
        entry['montant'] = choices[index]['amount']
        params['primes_imprimees'].append(entry)
    if seen != set(range(len(choices))):
        raise ReportInputError('INCOMPLETE_PRIME_MAPPING')
    return params


def confirmed_document_params(review: Mapping) -> dict:
    """Faits seuls : aucun secteur, profil, groupe ou régime conventionnel déduit."""
    params = {'champs_illisibles': {}}
    confirmed = review['confirmed_fields']
    fields = review['fields']
    selected = {}
    for source, target in FIELD_NAMES.items():
        field = fields.get(source, {})
        if field.get('value') is None and field.get('unreadable_reason'):
            params['champs_illisibles'][target] = str(field['unreadable_reason'])
        if source in confirmed and cited_value_usable(field, review, amount=source == 'base_salary'):
            if source == 'base_salary' and field.get('currency') != 'TND':
                continue
            selected[source] = field['value']
            if source != 'hire_date':
                params[target] = field['value']
    if 'work_hours_regime' in selected:
        if str(selected['work_hours_regime']) not in {'40', '42', '48'}:
            raise ValueError('Unusable hours regime')
        params['regime_heures'] = int(selected['work_hours_regime'])
    if 'hire_date' in selected and 'period_start' in selected:
        try:
            params['anciennete_annees'] = float(calculate_seniority_years(
                hire_date=selected['hire_date'], reference_date=selected['period_start']))
        except (SeniorityError, ValueError):
            params['anciennete_annees'] = None
    else:
        params['anciennete_annees'] = None

    return params
