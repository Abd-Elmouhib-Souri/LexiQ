"""Normalisation des valeurs lues sur un document (étape 2 de l'extracteur DS3).

Gemini recopie la valeur telle qu'elle est imprimée (« 424,100 », « 01/09/2019 », « 1 ب », « 208 h »).
Ce module la met au format du contrat ds3.v2 avec des règles fixes, écrites dans le code :
jamais par le modèle.

Règle commune : si la valeur ne peut pas être convertie sans deviner, la fonction renvoie None.
L'extracteur mettra alors le champ à null avec unreadable_reason = "valeur_incoherente".
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Final, Literal

# Chiffres arabes orientaux (٠-٩) et persans (۰-۹) -> chiffres latins ; virgule et séparateur arabes.
_DIGITS: Final = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789, ")
_CURRENCY: Final = re.compile(r"(TND|DT|D\.T\.?|د\.ت\.?|دينار|dinars?)", re.IGNORECASE)
_SPACES: Final = re.compile(r"[\s  ]+")


def to_latin_digits(text: str) -> str:
    """Remplace les chiffres arabes par des chiffres latins (« ٤٢٤ » -> « 424 »)."""
    return text.translate(_DIGITS)


# ------------------------------------------------------------------ montants


def normalize_amount(raw: str) -> str | None:
    """Montant imprimé -> chaîne à 3 décimales.

    « 424,100 » -> "424.100" ; « 1 275,000 DT » -> "1275.000" ; « 1.275,000 » -> "1275.000" ;
    « 56 » -> "56.000" ; « ٤٢٤٫١٠٠ » -> "424.100".
    Un seul séparateur = séparateur décimal (les fiches de paie tunisiennes impriment les millimes).
    Ambigu (« 1.275.000 », plus de 3 décimales) -> None.
    """
    text = _SPACES.sub("", _CURRENCY.sub("", to_latin_digits(raw))).strip()
    sign = ""
    if text.startswith("-"):
        sign, text = "-", text[1:]
    if not text or not re.fullmatch(r"[0-9.,]+", text) or not text[0].isdigit():
        return None
    seps = [c for c in text if c in ".,"]
    if not seps:
        integer, decimals = text, ""
    elif len(set(seps)) == 2:
        # Deux séparateurs différents : le dernier est décimal, l'autre sépare les milliers.
        decimal_sep = seps[-1]
        thousands_sep = "." if decimal_sep == "," else ","
        if seps.count(decimal_sep) != 1:
            return None
        integer, decimals = text.split(decimal_sep)
        groups = integer.split(thousands_sep)
        if not all(len(g) == 3 for g in groups[1:]) or not 1 <= len(groups[0]) <= 3:
            return None
        integer = "".join(groups)
    elif len(seps) == 1:
        integer, decimals = re.split(r"[.,]", text)
    else:
        return None  # « 1.275.000 » : milliers ou décimales ? On ne devine pas.
    if not integer or (seps and not decimals) or len(decimals) > 3:
        return None
    return f"{sign}{int(integer)}.{decimals.ljust(3, '0')}"


# ------------------------------------------------------------------ dates

_MONTHS: Final[dict[str, int]] = {
    # français
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6,
    "juillet": 7, "août": 8, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11,
    "décembre": 12, "decembre": 12,
    # arabe (noms utilisés en Tunisie)
    "جانفي": 1, "فيفري": 2, "مارس": 3, "أفريل": 4, "افريل": 4, "ماي": 5, "جوان": 6,
    "جويلية": 7, "أوت": 8, "اوت": 8, "سبتمبر": 9, "أكتوبر": 10, "اكتوبر": 10, "نوفمبر": 11,
    "ديسمبر": 12,
}


def _iso(year: int, month: int, day: int) -> str | None:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None  # ex. 31/02/2026


def normalize_date(raw: str) -> str | None:
    """Date imprimée -> "AAAA-MM-JJ".

    « 01/09/2019 », « 01-09-2019 », « 01.09.2019 », « 2019-09-01 », « ٠١/٠٩/٢٠١٩ » -> "2019-09-01".
    Ordre jour/mois/année (usage tunisien). Année sur 2 chiffres ou date impossible -> None.
    """
    text = to_latin_digits(raw).strip()
    if m := re.fullmatch(r"([0-9]{4})[-/.]([0-9]{1,2})[-/.]([0-9]{1,2})", text):
        return _iso(int(m[1]), int(m[2]), int(m[3]))
    if m := re.fullmatch(r"([0-9]{1,2})[-/.]([0-9]{1,2})[-/.]([0-9]{4})", text):
        return _iso(int(m[3]), int(m[2]), int(m[1]))
    return None


def month_period(raw: str) -> tuple[str, str] | None:
    """Mois de paie imprimé -> (premier jour, dernier jour).

    « Mars 2026 », « مارس 2026 », « 03/2026 » -> ("2026-03-01", "2026-03-31").
    """
    text = to_latin_digits(raw).strip().lower()
    month: int | None = None
    if m := re.fullmatch(r"([0-9]{1,2})[-/.]([0-9]{4})", text):
        month, year = int(m[1]), int(m[2])
    elif m := re.fullmatch(r"(\S+)\s+([0-9]{4})", text):
        month, year = _MONTHS.get(m[1]), int(m[2])
    if month is None or not 1 <= month <= 12:
        return None
    next_month = date(year + month // 12, month % 12 + 1, 1)
    last_day = date.fromordinal(next_month.toordinal() - 1)
    return date(year, month, 1).isoformat(), last_day.isoformat()


# ------------------------------------------------------------------ catégorie, heures, listes fermées

_AR_LETTERS: Final[dict[str, str]] = {"أ": "A", "ا": "A", "ب": "B", "ج": "C", "د": "D", "ه": "E", "هـ": "E"}


def normalize_category(raw: str) -> str | None:
    """Catégorie imprimée -> "3", "1B"…  (« 1 ب » -> "1B", « 1 أ » -> "1A", « 2b » -> "2B")."""
    text = _SPACES.sub("", to_latin_digits(raw)).replace("ـ", "")
    m = re.fullmatch(r"([0-9]{1,2})(.*)", text)
    if not m:
        return None
    letter = m[2]
    if letter == "":
        return m[1]
    letter = _AR_LETTERS.get(letter, letter.upper())
    return f"{m[1]}{letter}" if letter in {"A", "B", "C", "D", "E"} else None


_WEEKLY: Final = re.compile(
    r"(?:/|\bpar\b|\bla\b)?\s*(?:semaines?|sem\b\.?|hebdo(?:madaires?)?)|(?:/|في)?\s*ال?[أا]سبوع|[أا]سبوعيا")
# Voyelles et tanwin arabes (U+064B à U+0652) et tatweel, retirés avant de chercher l'unité : « أسبوعياً » -> « أسبوعيا ».
_ARABIC_MARKS: Final = re.compile("[\u064B-\u0652\u0640]")
_MONTHLY: Final = re.compile(r"(?:/|\bpar\b|\ble\b)?\s*(?:mois|mensuel(?:le)?s?)|(?:/|في)?\s*ال?شهر|شهريا")


def normalize_hours(raw: str) -> str | None:
    """Régime horaire imprimé -> heures par semaine ("40", "42" ou "48").

    Mensuel : 208 h -> "48" ; 173,33 h -> "40". Hebdomadaire 40, 42 ou 48 repris tel quel (D43 : 42 h/semaine,
    régime de certaines grilles, sans équivalent mensuel : 182 h/mois n'est pas converti).
    L'unité imprimée est respectée : « 48 h/semaine » -> "48", « 208 h/mois » -> "48" ; une valeur qui ne va pas
    avec son unité (« 208 h/semaine », « 48 h/mois ») -> None. Toute autre valeur -> None (pas de conversion inventée).
    """
    text = _ARABIC_MARKS.sub("", to_latin_digits(raw).lower())
    weekly, monthly = bool(_WEEKLY.search(text)), bool(_MONTHLY.search(text))
    if weekly and monthly:
        return None
    text = _MONTHLY.sub(" ", _WEEKLY.sub(" ", text))
    text = re.sub(r"(heures?|ساعات|ساعة|h(?:00)?|س)", " ", text).strip()
    text = _SPACES.sub("", text).replace(",", ".")
    try:
        value = float(text)
    except ValueError:
        return None
    if not weekly and abs(value - 208) < 0.01:
        return "48"
    if not weekly and (abs(value - 173.33) < 0.01 or abs(value - 173.3) < 0.01):
        return "40"
    if not monthly and value in (40, 42, 48):
        return str(int(value))
    return None


PAY_MODES: Final[dict[str, str]] = {
    "mensuel": "mensuel", "mensuelle": "mensuel", "شهري": "mensuel",
    "horaire": "horaire", "بالساعة": "horaire", "ساعي": "horaire",
}
EMPLOYMENT_STATUSES: Final[dict[str, str]] = {
    "permanent": "permanent", "titulaire": "permanent", "قار": "permanent",
    "temporaire": "temporaire", "وقتي": "temporaire",
    "occasionnel": "occasionnel", "عرضي": "occasionnel",
}


def normalize_enum(raw: str, vocabulary: dict[str, str]) -> str | None:
    """Mot imprimé -> valeur de la liste fermée, seulement s'il figure dans le vocabulaire.

    Pas de synonyme deviné : « CDD » n'est pas traduit en « temporaire » (c'est une interprétation).
    """
    return vocabulary.get(raw.strip().lower())


# ------------------------------------------------------------------ contrat de travail (D44)

SALARY_UNITS: Final[dict[str, str]] = {
    **PAY_MODES,
    "par mois": "mensuel", "mensuellement": "mensuel", "brut mensuel": "mensuel", "net mensuel": "mensuel",
    "par heure": "horaire", "de l'heure": "horaire",
    "journalier": "journalier", "journalière": "journalier", "par jour": "journalier", "يومي": "journalier",
}

# Formes bornées (mot entier) : « déterminée » oui, « à déterminer » non (revue DS1 de la PR #120).
_CDI: Final = re.compile(r"\bcdi\b|\bindetermine(?:e|es|s)?\b|غير\s*(?:معينة?|محددة?)(?!\S)")
_CDD: Final = re.compile(r"\bcdd\b|\bdetermine(?:e|es|s)?\b|(?<!\S)(?:معينة?|محددة?)(?!\S)")


# ------------------------------------------------------------------ devise (revues DS1 et DS4, PR #120)

# Codes ISO 4217 en cours, sauf TND. Un code n'est reconnu que collé à un montant (« 641,013 CAD », « USD 50 ») :
# un mot de trois lettres ailleurs sur la ligne, ou en minuscules, n'est pas une devise.
_ISO_CODES: Final = (
    "AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF "
    "CLP CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG "
    "HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA "
    "MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD "
    "RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SYP SZL THB TJS TMT TOP TRY TTD TWD TZS UAH UGX USD UYU "
    "UZS VES VND VUV WST XAF XCD XOF XPF YER ZAR ZMW ZWL"
).split()
# Un code ISO est aussi reconnu après un libellé de devise (« Devise : EUR », « العملة : USD »), et les codes les plus
# courants le sont seuls, en majuscules (« EUR », « USD »…).
_ISO_AFTER_LABEL: Final = re.compile(r"(?:devise|monnaie|currency|العملة)\s*:?\s*(?P<code>[A-Z]{3})(?![A-Za-z])",
                                     re.IGNORECASE)
_COMMON_ISO: Final = re.compile(r"(?<![A-Za-z])(?:EUR|USD|GBP|CHF|CAD|JPY|CNY|SAR|AED|QAR|KWD|DZD|LYD|MAD)(?![A-Za-z])")
_ISO_NEAR_AMOUNT: Final = re.compile(
    r"(?:\d[\d\s.,]*\s*(?P<after>[A-Z]{3})(?![A-Za-z]))|(?:(?<![A-Za-z])(?P<before>[A-Z]{3})\s*\d)")

# Les autres dinars en circulation (Algérie, Bahreïn, Irak, Jordanie, Koweït, Libye, Serbie, et le denar macédonien) :
# « dinars » suivi de l'un de ces noms n'est pas le dinar tunisien.
_OTHER_DINAR: Final = re.compile(
    r"\b(?:dinars?|denars?)\s+(?:alg[ée]riens?|bahre[iï]n(?:is?|iens?)|irakiens?|iraqiens?|jordaniens?|"
    r"kowe[iï]tiens?|libyens?|serbes?|mac[ée]doniens?)\b"
    r"|(?:دينار|دنانير)\s*(?:ال)?(?:جزائري|بحريني|عراقي|أردني|اردني|كويتي|ليبي|صربي|مقدوني)",
    re.IGNORECASE)

# Noms et symboles d'autres devises (liste ouverte : complète les codes ISO ci-dessus pour les montants écrits en
# toutes lettres ; une devise oubliée ici reste refusée sur un contrat, faute de dinar tunisien imprimé).
_FOREIGN_WORDS: Final = re.compile(
    r"\b(?:euros?|dollars?|livres?\s+sterling|francs?|yens?|yuans?|riyals?|rials?|dirhams?|roupies?|roubles?|"
    r"lires?|livres?\s+(?:turques?|libanaises?|égyptiennes?)|couronnes?|zlotys?|réals?|pesos?)\b"
    r"|[€$£¥₹₽₩₺₪﷼]|يورو|أورو|اورو|دولار|درهم|ريال|جنيه|ليرة|روبية|ين\s*ياباني|فرنك",
    re.IGNORECASE)

# Dinar tunisien imprimé : TND, DT, D.T., د.ت, « dinar(s) tunisien(s) », « دينار تونسي », ou « dinar(s) », « دينار »,
# « دنانير » seuls (un document tunisien), à condition qu'aucun autre dinar ne soit nommé.
_TUNISIAN_DINAR: Final = re.compile(
    r"\bTND\b|(?<![A-Za-z])D\.?\s?T\b\.?|د\.\s?ت|\bdinars?\b|دينار|دنانير", re.IGNORECASE)

# Millime : sous-unité du dinar (1 dinar = 1000 millimes). Un nombre libellé en millimes n'est pas un montant en
# dinars : il n'est jamais renvoyé tel quel en TND, et rien n'est converti (revue DS1 de la PR #120).
_MILLIMES: Final = re.compile(r"\bmillimes?\b|\bmill\.|مليمات|مليما|مليم", re.IGNORECASE)

CurrencyStatus = Literal["tnd", "etrangere", "millimes", "absente"]


_TOKENS: Final = re.compile(r"[^\W\d_]+|\d+(?:[.,\u00a0\u202f\u2009 ]\d+)*")
_DINAR_ABBREVIATION: Final = re.compile(r"(?<![A-Za-z])D\.\s?T\b\.?|د\.\s?ت", re.IGNORECASE)
_MONEY_WORDS: Final = frozenset({"tnd", "dt", "dinar", "dinars", "devise", "monnaie", "currency", "دينار", "دنانير",
                                 "العملة"})


def _iso_in_money_context(line: str) -> bool:
    """Revue DS4 de la PR #120 : un code ISO, même en minuscules (« cad », « usd »), est une devise quand il est
    collé à un montant, ou qu'il suit le dinar, un autre code ou un libellé de devise (« 641,013 TND cad »,
    « 641,013 dinars usd », « Devise : cad »). Hors de ces contextes, un mot de trois lettres n'est pas une devise."""
    # « D.T. », « D.T », « د.ت » : abréviations ponctuées du dinar, lues comme un seul mot (revue DS4 de la PR #120)
    tokens = _TOKENS.findall(_DINAR_ABBREVIATION.sub(" DT ", line))
    for index, token in enumerate(tokens):
        if len(token) != 3 or token.upper() not in _ISO_CODES:
            continue
        before = tokens[index - 1] if index else ""
        after = tokens[index + 1] if index + 1 < len(tokens) else ""
        if (before[:1].isdigit() or after[:1].isdigit() or before.lower() in _MONEY_WORDS
                or before.upper() in _ISO_CODES or before.upper() == "TND"):
            return True
    return False


def currency_status(text: str) -> CurrencyStatus:
    """Devise imprimée sur une ligne : "tnd" (dinar tunisien reconnu sans ambiguïté), "etrangere" (une autre devise,
    ou une devise ambiguë, est imprimée, même à côté du dinar), "millimes" (la sous-unité du dinar est imprimée sur
    la ligne : un nombre de cette ligne peut être en millimes, il n'est pas renvoyé en TND), "absente" (aucune devise
    imprimée).

    Revues DS1 et DS4 de la PR #120 : la décision repose sur l'identification positive du dinar tunisien, pas sur une
    liste de devises interdites. « dinars algériens » est "etrangere" ; « 641,013 CAD », « JPY », « SAR » aussi (code
    ISO collé au montant). Une ligne qui imprime à la fois le dinar et une autre devise est "etrangere" (ambiguë)."""
    line = to_latin_digits(text)
    if _OTHER_DINAR.search(line) or _FOREIGN_WORDS.search(line) or _COMMON_ISO.search(line):
        return "etrangere"
    for labelled in _ISO_AFTER_LABEL.finditer(line):  # toutes les déclarations « Devise : … » (revue DS4)
        if labelled.group("code").upper() in _ISO_CODES:
            return "etrangere"
    if _iso_in_money_context(line):
        return "etrangere"
    for match in _ISO_NEAR_AMOUNT.finditer(line):
        code = match.group("after") or match.group("before") or ""
        if code in _ISO_CODES:
            return "etrangere"
    if _MILLIMES.search(line):
        return "millimes"
    return "tnd" if _TUNISIAN_DINAR.search(line) else "absente"


def foreign_currency(text: str) -> bool:
    """La ligne imprime-t-elle une devise autre que le dinar tunisien, ou une devise ambiguë ? Le contrat ds3.v2 ne
    porte que des montants en TND : un montant sur une telle ligne n'est jamais rendu (revues DS1 et DS4, PR #120)."""
    return currency_status(text) == "etrangere"


def dinar_printed(text: str) -> bool:
    """La ligne imprime-t-elle le dinar tunisien sans ambiguïté (TND, DT, D.T., dinars, دينار, د.ت) ?"""
    return currency_status(text) == "tnd"


def dinar_named(text: str) -> bool:
    """Le texte (un document entier) nomme-t-il le dinar tunisien, sans autre devise ? Un montant en toutes lettres
    « … dinars … millimes » compte : c'est la ligne de chaque montant qui décide s'il est renvoyé."""
    return currency_status(text) != "etrangere" and _TUNISIAN_DINAR.search(to_latin_digits(text)) is not None


def normalize_contract_type(raw: str) -> str | None:
    """Type de contrat imprimé -> "CDI" ou "CDD", sinon None (D44, liste fermée).

    Reconnu seulement à partir du libellé imprimé du type : « CDI », « Contrat à durée indéterminée »,
    « عقد شغل لمدة غير معينة » -> "CDI" ; « CDD », « à durée déterminée », « لمدة معينة » -> "CDD".
    Formes bornées : « Durée à déterminer » ne déclare pas un CDD -> None. Les deux à la fois (ambigu) ou aucun -> None. Jamais déduit d'une date de fin : ce n'est pas le rôle de cette
    fonction, qui ne voit que le libellé, et ce n'est pas une qualification juridique.
    """
    text = "".join(ch for ch in unicodedata.normalize("NFKD", raw.casefold()) if not unicodedata.combining(ch))
    text = " ".join(text.replace("ـ", "").split())
    is_cdi = _CDI.search(text) is not None
    is_cdd = _CDD.search(_CDI.sub(" ", text)) is not None
    if is_cdi == is_cdd:
        return None
    return "CDI" if is_cdi else "CDD"


# ------------------------------------------------------------------ facture (D112)

_TND: Final = re.compile(r"^(?:tnd|dt|d\.\s*t\.?|dinars?(?: tunisiens?)?|دينار(?: تونسي)?|د\.\s*ت\.?)$")
_VAT: Final = re.compile(r"^(?:tva\s*:?\s*)?%?\s*([0-9]{1,2})(?:[.,]0+)?\s*%?$")  # « % 7 » : couche texte RTL


def normalize_currency(raw: str) -> str | None:
    """Devise imprimée -> "TND" si c'est le dinar, sinon None (D112).

    Le contrat ds3.v2 ne porte que des montants en TND : une autre devise (EUR, €, USD…) n'est pas convertie, elle
    rend la facture incohérente (`valeur_incoherente`) et ses montants ne sont pas renvoyés.
    """
    text = " ".join(raw.casefold().replace("ـ", "").split())
    return "TND" if _TND.match(text) else None


def normalize_vat_rate(raw: str) -> str | None:
    """Taux de TVA imprimé -> nombre entier en pourcentage : « 19 % » -> "19", « 7,00% » -> "7" (D112).

    Un seul taux, entier, d'au plus deux chiffres ; sinon None (plusieurs taux, « exonéré », « 6,5 % »…). Pas de
    liste fermée des taux : un ancien taux réellement imprimé (18 %) est rendu tel quel, jamais corrigé.
    """
    match = _VAT.match(" ".join(to_latin_digits(raw).casefold().split()))
    return str(int(match.group(1))) if match else None


# ------------------------------------------------------------------ grille de salaires (D114)

_LONG_DATE: Final = re.compile(r"(\d{1,2}|غرة|1er)\s*(?:er)?\s+(\S+)\s+(\d{4})")


def normalize_long_date(raw: str) -> str | None:
    """Date imprimée, aussi en toutes lettres : « 1er mai 2024 », « 1 ماي 2010 », « غرة جانفي 2025 » ->
    "AAAA-MM-JJ" ; sinon comme `normalize_date` (« 01/05/2024 »)."""
    if (iso := normalize_date(raw)) is not None:
        return iso
    match = _LONG_DATE.fullmatch(" ".join(to_latin_digits(raw).casefold().split()))
    if match is None or (month := _MONTHS.get(match[2])) is None:
        return None
    day = 1 if match[1] in ("غرة", "1er") else int(match[1])
    return _iso(int(match[3]), month, day)


_UNIT_WORDS: Final = (
    ("TND/heure", re.compile(r"heure|horaire|ساعة|الساعة|بالساعة")),
    ("TND/jour", re.compile(r"\bjours?\b|journali|يوم|اليوم|باليوم")),
    ("TND/mois", re.compile(r"\bmois\b|mensuel|شهر|الشهر|شهري")),
)


def normalize_grid_unit(raw: str) -> str | None:
    """Unité imprimée d'une grille : « dinars par mois », « الأجر الشهري » -> "TND/mois" ; heure, jour de même.
    Aucun mot d'unité, ou plusieurs -> None."""
    text = raw.casefold()
    found = {unit for unit, pattern in _UNIT_WORDS if pattern.search(text)}
    return found.pop() if len(found) == 1 else None


# ------------------------------------------------------------------ nom d'une personne (D115)

_CIVILITY: Final = re.compile(
    r"^(?:(?:m|mr|mme|mlle|melle|monsieur|madame|mademoiselle|dr)\.?|السيد|السيدة|السيّد|السيّدة|الآنسة)(?:\s+|$)",
    re.IGNORECASE)
_SEVERAL_PEOPLE: Final = re.compile(r"^(?:et|&|و)(?:\s|$)", re.IGNORECASE)


def normalize_person_name(raw: str) -> str | None:
    """Nom d'une personne sans la civilité imprimée devant : « Mme Leila Hamdi » -> « Leila Hamdi », « السيدة هالة »
    -> « هالة ». La civilité n'est pas une partie du nom, et DS1 compare les noms d'un document à l'autre (fiche de
    paie, contrat). Rien d'autre n'est changé ; une civilité seule (« Mme ») -> None. Plusieurs personnes
    (« Mr. et Mme Hamdi », « السيد و السيدة … ») : le texte imprimé est rendu tel quel, sans rien retirer (revue DS5
    de la PR #126)."""
    text = " ".join(raw.split())
    stripped = _CIVILITY.sub("", text, count=1).strip()
    if _SEVERAL_PEOPLE.match(stripped):
        return text
    return stripped or None
