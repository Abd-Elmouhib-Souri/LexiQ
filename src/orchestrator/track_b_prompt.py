"""Safe extraction of explicit DS5 parameters from a user prompt.

This module is deliberately rule-based: it standardizes only wording that is
present in the message and never fills a payroll value from a guess or a Card.
The resulting parameters are still validated by the Track B JSON schema.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from datetime import date as calendar_date
from typing import Any, Mapping

from .sector_mapping import needs_sector_clarification, resolve_active_ds5_sector
from .payroll_scope import normalize
from .seniority import calculate_seniority_years


@dataclass(frozen=True, slots=True)
class TrackBPromptExtraction:
    """One operation and its explicit parameters, ready for contract validation."""

    operation: str | None
    params: Mapping[str, Any]
    missing: tuple[str, ...]
    sector_clarification: bool = False


_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_CATEGORY_RE = re.compile(
    r"\bcat(?:é|e)gorie\s*(?:n[°o.]?\s*)?([a-zA-Z][a-zA-Z0-9_-]*|[0-9]+[a-zA-Z]?)\b",
    re.IGNORECASE,
)
_SENIORITY_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*ans?\s*(?:d(?:['’]\s*|\s+))?anciennet(?:é|e)\b", re.IGNORECASE)
_SUBCATEGORY_RE = re.compile(r"\bsous[ -]cat(?:é|e)gorie\s*(?:n[°o.]?\s*)?([0-9a-zA-Z_-]+)\b", re.IGNORECASE)


def extract_track_b_prompt(message: str) -> TrackBPromptExtraction:
    """Extract explicit v0 values for SMIG, salary base, or a prime request."""

    lowered = message.casefold()
    operation = _operation(lowered)
    if operation is None:
        return TrackBPromptExtraction(None, {}, ("operation",))

    date = _first_date(message)
    if operation == "smig":
        params: dict[str, Any] = {}
        if "mensuel" in lowered or "شهري" in lowered:
            params["mode"] = "mensuel"
        elif "horaire" in lowered or "بالساعة" in lowered or "اجر الساعة" in normalize(lowered):
            params["mode"] = "horaire"
        regime = re.search(r"\b(40|48)\s*(?:h(?:eures?)?\b|ساعة)", lowered)
        if regime:
            params["regime_heures"] = int(regime.group(1))
        if date:
            params["date"] = date
        return TrackBPromptExtraction("smig", params, _missing(params, "mode", "regime_heures", "date"))

    secteur = _secteur(lowered)
    if operation == "salaire_base":
        population = _population(lowered, secteur)
        categorie = _match_group(_CATEGORY_RE, message) or _match_group(re.compile(r'الصنف\s+([0-9]+[A-Za-z]?)'), message)
        if categorie is None and secteur == 'BANQUES' and re.search(r'عون خدمات من الدرجة الثانية', normalize(message)):
            categorie = 'agent_services_2'
        params = _without_none({
            "secteur": secteur,
            "population": population,
            "categorie": categorie,
            "sous_categorie": _match_group(_SUBCATEGORY_RE, message),
            "anciennete_annees": _seniority(message, date),
            "date": date,
        })
        # Population is a DS5 business rule, not a universal DS1 requirement:
        # a single-population sector (for example Assurance when it is added)
        # may calculate without it. Multi-population sectors refuse a missing
        # population with their public PARAM_INVALIDE response.
        required = ["secteur", "categorie", "date"]
        if not (secteur == "BATIMENT_TRAVAUX_PUBLICS" and population == "ouvriers_occasionnels"):
            required.append("anciennete_annees")
        if secteur == "BATIMENT_TRAVAUX_PUBLICS" and population == "ouvriers_occasionnels" and categorie in {"6", "7"}:
            required.append("sous_categorie")
        return TrackBPromptExtraction(
            "salaire_base", params,
            _missing(params, *required), _sector_ambiguous(message),
        )

    params = _without_none({
        "secteur": secteur,
        "code": _prime_code(lowered),
        "date": date,
        "groupe": _group(lowered, secteur),
        "transport_assure": _transport_assure(lowered),
        "condition_remplie": _condition_remplie(lowered),
    })
    return TrackBPromptExtraction(
        "prime", params, _missing(params, "secteur", "code", "date"), _sector_ambiguous(message),
    )


def _operation(message: str) -> str | None:
    text = normalize(message)
    if "smig" in message or 'الاجر الادني المضمون' in text:
        return "smig"
    if "salaire de base" in message or "salaire base" in message or 'الاجر الاساسي' in text or 'اجر الساعة' in text:
        return "salaire_base"
    if "prime" in message or "منحة" in message:
        return "prime"
    return None


def _secteur(message: str) -> str | None:
    """Résoudre D30 ou les libellés de grilles explicitement confirmés par DS5."""

    resolved = resolve_active_ds5_sector(message)
    if resolved:
        return resolved
    matches = _explicit_payroll_sectors(message)
    return next(iter(matches)) if len(matches) == 1 else None


def _explicit_payroll_sectors(message: str) -> set[str]:
    # Libellés de grilles DS5 confirmés dans le lot fourni par DS5 ; ils ne
    # modifient ni D21 ni D30 et ne servent pas au filtrage juridique DS2.
    text = normalize(message)
    labels = {
        r'\btextile\b|النسيج': 'TEXTILE',
        r'\bboulangeries?\b|المخابز': 'BOULANGERIES',
        r'البناء والاشغال العمومية': 'BATIMENT_TRAVAUX_PUBLICS',
        r'metallurgie et (?:le )?batiment': 'METALLURGIE_BATIMENT',
    }
    return {code for pattern, code in labels.items() if re.search(pattern, text)}


def _sector_ambiguous(message: str) -> bool:
    explicit = _explicit_payroll_sectors(message)
    existing = resolve_active_ds5_sector(message)
    if len(explicit | ({existing} if existing else set())) > 1:
        return True
    if explicit:
        # N'accepter cette exception que pour un seul secteur : un autre
        # secteur reconnu dans D30 reste une ambiguïté.
        from .sector_mapping import _matched_sectors
        known = {s.get('ds5_code') for s in _matched_sectors(message.casefold())}
        return len(explicit | known) > 1
    return needs_sector_clarification(message)


def _population(message: str, _secteur: str | None) -> str | None:
    """Accepter un code explicite ou un libellé confirmé pour ce secteur.

    Un métier générique comme ``technicien`` ne suffit pas : sa signification
    dépend du secteur. Aucune correspondance globale de métiers n'est appliquée.
    """

    match = re.search(r"\bpopulation\s*(?:=|:)?\s*([a-z][a-z0-9_-]*)", message, re.IGNORECASE)
    if match:
        return match.group(1).replace("-", "_")
    # Libellés explicites, limités au secteur de la grille concernée.
    text = normalize(message)
    if _secteur == 'METALLURGIE_BATIMENT' and 'agent administratif' in text:
        return 'admin_tech'
    if _secteur == 'BATIMENT_TRAVAUX_PUBLICS' and ('عامل عرضي' in text or 'ouvrier occasionnel' in text):
        return 'ouvriers_occasionnels'
    if _secteur == 'BOULANGERIES' and ('عون اداري' in text or 'agent administratif' in text):
        return 'administratifs'
    if _secteur == 'TEXTILE' and re.search(r'\bmensuel\b', text):
        return 'mensuels'
    return None


def _prime_code(message: str) -> str | None:
    codes = {
        "transport": "prime_transport",
        "panier": "prime_panier_qefa",
        "logement": "prime_logement",
        "présence": "prime_presence",
        "presence": "prime_presence",
        "déplacement": "prime_deplacement_chantier",
        "deplacement": "prime_deplacement_chantier",
        "hauteur": "prime_travail_en_hauteur",
        "الحضور": "prime_presence",
        "النقل": "prime_transport",
    }
    return next((code for term, code in codes.items() if term in message), None)


def _group(message: str, secteur: str | None = None) -> str | None:
    if "cadres" in message or "cadre" in message:
        return "cadres"
    if "exécution et maîtrise" in message or "execution et maitrise" in message:
        return "execution_et_maitrise"
    # Correspondance confirmée par DS5 pour la construction métallique ;
    # elle n'est pas étendue aux autres conventions.
    if secteur == 'METALLURGIE_BATIMENT' and re.search(r"\bagent(?:s)? d['’]execution\b", normalize(message)):
        return 'execution_et_maitrise'
    return None


def _transport_assure(message: str) -> bool | None:
    if "transport non assuré" in message or "transport non assure" in message:
        return False
    if "transport assuré" in message or "transport assure" in message:
        return True
    return None


def _condition_remplie(message: str) -> bool | None:
    if "condition non remplie" in message:
        return False
    if "condition remplie" in message:
        return True
    return None


def _first_date(message: str) -> str | None:
    dates = [value for role, value in _dated_roles(message) if role == 'calculation']
    return dates[0] if dates and None not in dates and len(set(dates)) == 1 else None


def _match_group(pattern: re.Pattern[str], message: str) -> str | None:
    match = pattern.search(message)
    return match.group(1) if match else None


def _seniority(message: str, reference_date: str | None = None) -> int | float | None:
    # Le jour de référence doit être explicite : aucun « aujourd'hui » implicite.
    hires = [value for role, value in _dated_roles(message) if role == 'hire']
    if hires and reference_date:
        if None not in hires:
            if len(set(hires)) != 1 or hires[0] > reference_date:
                return None
            return float(calculate_seniority_years(hire_date=hires[0], reference_date=reference_date))
    half = re.search(r"(\d+)\s*ans?\s+et\s+demi", message, re.IGNORECASE)
    if half:
        return int(half.group(1)) + 0.5
    arabic = normalize(message)
    words = {'ثلاث': 3, 'ثلاثة': 3, 'اربع': 4, 'اربعة': 4, 'خمس': 5, 'خمسة': 5}
    for word, value in words.items():
        if re.search(r'\b' + word + r'\s+سنوات\s+ونصف\s+اقدمية', arabic):
            return value + 0.5
    value = _match_group(_SENIORITY_RE, message)
    if value is None:
        return None
    number = value.replace(",", ".")
    return float(number) if "." in number else int(number)


_MONTHS = {
    'janvier': 1, 'جانفي': 1, 'fevrier': 2, 'فيفري': 2,
    'mars': 3, 'مارس': 3, 'avril': 4, 'افريل': 4, 'mai': 5, 'ماي': 5,
    'juin': 6, 'جوان': 6, 'juillet': 7, 'جويلية': 7, 'aout': 8, 'اوت': 8,
    'septembre': 9, 'سبتمبر': 9, 'octobre': 10, 'اكتوبر': 10,
    'novembre': 11, 'نوفمبر': 11, 'decembre': 12, 'ديسمبر': 12,
}


def _date_mentions(text: str) -> list[tuple[int, int, str | None, bool]]:
    dates: list[tuple[int, int, str | None, bool]] = []
    for match in _DATE_RE.finditer(text):
        try:
            value = calendar_date.fromisoformat(match.group()).isoformat()
        except ValueError:
            value = None
        dates.append((match.start(), match.end(), value, True))
    for month, number in _MONTHS.items():
        for match in re.finditer(r'(?:(\d{1,2})(?:er)?\s+)?\b' + month + r'\s+(\d{4})\b', text):
            try:
                value = calendar_date(int(match.group(2)), number, int(match.group(1) or 1)).isoformat()
            except ValueError:
                value = None
            dates.append((match.start(), match.end(), value, match.group(1) is not None))
    return sorted(dates)


_HIRE_CUE = re.compile(r"\b(?:embauch\w*|recrut\w*|engag\w*|entree?)\b|prise de poste|en poste depuis|travaille depuis|تاريخ\s+(?:الانتداب|التوظيف|التعيين|الالتحاق)|انتدب|التحق")
_OTHER_DATE_CUE = re.compile(r"date de naissance|\bnee? le\b|تاريخ الولادة")
_REFERENCE_CUE = re.compile(r'\b(?:periode|reference|calcul|calcule|calculer)\b|فترة|تاريخ الحساب')


def _dated_roles(message: str) -> list[tuple[str, str | None]]:
    """Distinguer période demandée et dates personnelles avant toute extraction.

    Le contexte précédent chaque date est borné par la date précédente : un
    marqueur d'embauche ne contamine pas la période suivante. « en » et « au »
    seuls ne changent pas une embauche en date de calcul.
    """
    text = normalize(message)
    result = []
    previous_end = 0
    for start, end, value, exact in _date_mentions(text):
        prefix = text[previous_end:start]
        hire = list(_HIRE_CUE.finditer(prefix))
        other = list(_OTHER_DATE_CUE.finditer(prefix))
        role = 'calculation'
        if hire or other:
            cue = max([('hire', m) for m in hire] + [('other', m) for m in other], key=lambda pair: pair[1].start())
            if not _REFERENCE_CUE.search(prefix[cue[1].end():]):
                role = cue[0]
        # Le premier jour normalise une période mensuelle demandée ; il ne
        # peut jamais compléter une date d'embauche dont le jour est inconnu.
        result.append((role, value if role != 'hire' or exact else None))
        previous_end = end
    return result


def _without_none(values: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}


def _missing(values: Mapping[str, Any], *required: str) -> tuple[str, ...]:
    return tuple(key for key in required if key not in values)
