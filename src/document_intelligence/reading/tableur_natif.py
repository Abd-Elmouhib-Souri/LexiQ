"""Lecteur de tableurs (partie B, D113) : XLSX et CSV -> représentation intermédiaire.

Le contenu d'un tableur est natif : il est lu tel quel (confiance 1.0), sans OCR et sans dépendance supplémentaire
(zipfile, xml.etree et csv de Python).

Une ligne de texte par **rangée non vide**, les cases non vides séparées par deux espaces (comme les colonnes d'un
PDF : « Salaire de base  641.013 »). Le numéro de la ligne est **le numéro de la rangée** du tableur : `p1_l12` =
feuille 1, rangée 12. La « page » est la feuille (XLSX) ; un CSV a une seule page. Pas de bbox (`None`), comme un DOCX
(D45) : la citation donne la feuille, la rangée et son texte exact.

XLSX : ce qui est lu, c'est **ce qu'Excel affiche** :
- texte (partagé ou dans la case), nombre, booléen, erreur (« #DIV/0! ») ;
- formule : sa **dernière valeur calculée**, enregistrée dans le fichier (une formule sans valeur est signalée) ;
- nombre avec un format à décimales fixes (« 0.000 », « #,##0.000 ») : arrondi à ces décimales, sans séparateur de
  milliers (« 63.986 ») ; sans format : la valeur telle qu'enregistrée (« 641.013 ») ;
- date (format de date) : « JJ/MM/AAAA » ; pourcentage : « 19 % » ;
- le nom de chaque feuille, sur la ligne 0 de sa page.
Ce qui n'est pas lu : les feuilles, rangées et colonnes **masquées** (signalées par un avertissement), les
commentaires, les graphiques et les images.

CSV : séparateur deviné (« ; », « , », tabulation, « | ») ; encodage UTF-8, sinon Windows-1256 (arabe et
français, avertissement). Les nombres sont recopiés tels qu'écrits (« 520,300 »).

Au-delà de MAX_ROWS rangées non vides, la suite n'est pas lue (avertissement) : le texte envoyé à Gemini reste court.

Usage (depuis la racine du dépôt) :
    python -m src.document_intelligence.reading.tableur_natif fichier.xlsx
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from typing import Any, Final
from xml.etree import ElementTree as ET

from src.document_intelligence.intermediate import (
    IntermediateDocument,
    PageContent,
    TextLine,
    detect_language,
    is_unreadable_line,
)
from src.document_intelligence.reading.docx_natif import MAX_XML_BYTES, clean_text

XLSX_READER: Final = "xlsx_natif-0.1"
CSV_READER: Final = "csv_natif-0.1"
ROW_SEPARATOR: Final = "  "
MAX_ROWS: Final = 1000
"""Rangées non vides lues au plus, toutes feuilles confondues."""

S: Final = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R: Final = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG: Final = "{http://schemas.openxmlformats.org/package/2006/relationships}"

_CELL_REF: Final = re.compile(r"([A-Z]+)([0-9]+)")


class TableurError(ValueError):
    """Fichier qui n'est pas un XLSX ou un CSV lisible."""


@dataclass(frozen=True)
class _Format:
    """Format d'une case, tel qu'Excel l'écrit (« #,##0.000 "€" », « mmm-yy »…), découpé en sections ; voir _render."""

    code: str = "General"


@dataclass
class _Rows:
    """Rangées lues : (page, numéro de rangée, texte), dans l'ordre, avec la limite MAX_ROWS."""

    items: list[tuple[int, int, str]] = field(default_factory=list)
    truncated: bool = False
    count: int = 0  # rangées de données (hors noms de feuilles)

    def add(self, page: int, number: int, cells: list[str]) -> None:
        text = ROW_SEPARATOR.join(c for c in (clean_text(cell) for cell in cells) if c)
        if not text:
            return
        if number > 0:
            if self.count >= MAX_ROWS:
                self.truncated = True
                return
            self.count += 1
        self.items.append((page, number, text))


# ------------------------------------------------------------------ formats et valeurs (XLSX)


# Formats intégrés d'Excel (numéros fixes), écrits comme sur un poste en français (date courte JJ/MM/AAAA).
_BUILTIN: Final[dict[int, str]] = {
    0: "General", 1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 9: "0%", 10: "0.00%", 11: "0.00E+00",
    12: "# ?/?", 13: "# ??/??", 14: "dd/mm/yyyy", 15: "d-mmm-yy", 16: "d-mmm", 17: "mmm-yy", 18: "h:mm AM/PM",
    19: "h:mm:ss AM/PM", 20: "h:mm", 21: "h:mm:ss", 22: "dd/mm/yyyy h:mm", 37: "#,##0;(#,##0)", 38: "#,##0;(#,##0)",
    39: "#,##0.00;(#,##0.00)", 40: "#,##0.00;(#,##0.00)", 45: "mm:ss", 46: "[h]:mm:ss", 47: "mm:ss.0", 48: "##0.0E+0",
    49: "@",
}
_MONTHS_SHORT: Final = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.",
                        "déc.")
_MONTHS_LONG: Final = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
                       "octobre", "novembre", "décembre")
_DAYS_SHORT: Final = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")
_DAYS_LONG: Final = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
_DATE_TOKEN: Final = re.compile(r"\[h+\]|\[m+\]|\[s+\]|am/pm|a/p|y+|m+|d+|h+|s+(?:\.0+)?", re.IGNORECASE)
_PLACEHOLDER: Final = re.compile(r"[0#?][0#?,.]*")


def _sections(code: str) -> list[str]:
    """Sections d'un format (positif ; négatif ; zéro ; texte), sans couper dans un texte entre guillemets."""
    parts, current, quoted, i = [], "", False, 0
    while i < len(code):
        ch = code[i]
        if ch == '"':
            quoted = not quoted
        elif ch == "\\" and not quoted and i + 1 < len(code):
            current += code[i:i + 2]
            i += 2
            continue
        elif ch == ";" and not quoted:
            parts.append(current)
            current = ""
            i += 1
            continue
        current += ch
        i += 1
    parts.append(current)
    return parts


def _literal_parts(section: str) -> list[tuple[str, str]]:
    """Découpe une section en ("lit", texte affiché tel quel) et ("code", morceau de format à interpréter).

    Texte entre guillemets, caractère échappé (\\x), bloc de devise [$EUR-40C] -> « EUR » ou [$€-x] -> « € » : affichés.
    Couleur ou condition ([Red], [>=100]) : rien. « _x » (espace de la largeur de x) : une espace. « *x » : rien."""
    out: list[tuple[str, str]] = []
    i = 0
    while i < len(section):
        ch = section[i]
        if ch == '"':
            end = section.find('"', i + 1)
            end = len(section) if end < 0 else end
            out.append(("lit", section[i + 1:end]))
            i = end + 1
        elif ch == "\\" and i + 1 < len(section):
            out.append(("lit", section[i + 1]))
            i += 2
        elif ch == "[":
            end = section.find("]", i)
            end = len(section) if end < 0 else end
            block = section[i + 1:end]
            if block.startswith("$"):
                out.append(("lit", block[1:].split("-")[0]))
            elif re.fullmatch(r"h+|m+|s+", block, re.IGNORECASE):
                out.append(("code", f"[{block}]"))  # durée écoulée : interprétée avec la date
            i = end + 1
        elif ch == "_" and i + 1 < len(section):
            out.append(("lit", " "))
            i += 2
        elif ch == "*" and i + 1 < len(section):
            i += 2
        else:
            out.append(("code", ch))
            i += 1
    return out


def _is_date(parts: list[tuple[str, str]]) -> bool:
    code = "".join(text for kind, text in parts if kind == "code")
    return re.search(r"[dmyhs]", code.replace("General", ""), re.IGNORECASE) is not None


def _format_of(code: str) -> _Format:
    return _Format(code or "General")


def _builtin_format(num_fmt_id: int) -> _Format:
    return _Format(_BUILTIN.get(num_fmt_id, "General"))


def _styles(root: ET.Element | None) -> list[_Format]:
    """Format de chaque style de case (cellXfs), dans l'ordre de l'attribut s des cases."""
    if root is None:
        return []
    custom: dict[int, _Format] = {}
    num_fmts = root.find(f"{S}numFmts")
    for fmt in num_fmts.findall(f"{S}numFmt") if num_fmts is not None else []:
        custom[int(fmt.get("numFmtId", "0"))] = _format_of(fmt.get("formatCode", ""))
    xfs = root.find(f"{S}cellXfs")
    formats: list[_Format] = []
    for xf in xfs.findall(f"{S}xf") if xfs is not None else []:
        fmt_id = int(xf.get("numFmtId", "0"))
        formats.append(custom.get(fmt_id) or _builtin_format(fmt_id))
    return formats


def _general(number: Decimal) -> str:
    """Format « Standard » : la valeur telle qu'enregistrée (forme la plus courte)."""
    if abs(number) >= Decimal("1e15"):
        text = format(number, "f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    return repr(float(number)).removesuffix(".0")


def _render_date(number: Decimal, parts: list[tuple[str, str]], date1904: bool) -> str:
    """Date ou heure, jeton par jeton comme Excel : seul ce que le format affiche est écrit (« mmm-yy » -> « janv.-22 » :
    aucun jour n'est ajouté). « m » après une heure ou avant des secondes = minutes."""
    # Dates sans fuseau ; timezone.utc et non datetime.UTC (alias de Python 3.11) : le poste DS1/OCR est en 3.10.
    utc = timezone.utc  # noqa: UP017
    base = datetime(1904, 1, 1, tzinfo=utc) if date1904 else datetime(1899, 12, 30, tzinfo=utc)
    moment = base + timedelta(seconds=round(float(number) * 86400))  # arrondi à la seconde, comme Excel
    code = "".join(text if kind == "code" else "\x00" for kind, text in parts)
    literals = iter(text for kind, text in parts if kind == "lit")
    twelve = re.search(r"am/pm|a/p", code, re.IGNORECASE) is not None
    tokens = list(_DATE_TOKEN.finditer(code))
    out: list[str] = []
    position = 0
    for k, match in enumerate(tokens):
        out.append(_fill(code[position:match.start()], literals))
        token = match.group().lower()
        before = tokens[k - 1].group().lower() if k else ""
        after = tokens[k + 1].group().lower() if k + 1 < len(tokens) else ""
        minutes = token.startswith("m") and (before.startswith(("h", "[h")) or after.startswith("s"))
        out.append(_date_token(token, moment, number, minutes, twelve))
        position = match.end()
    out.append(_fill(code[position:], literals))
    return "".join(out)


def _fill(code: str, literals: Any) -> str:
    return "".join(next(literals, "") if ch == "\x00" else ch for ch in code)


def _date_token(token: str, moment: datetime, number: Decimal, minutes: bool, twelve: bool) -> str:
    if token.startswith("[h"):
        return str(int(number * 24))
    if token.startswith("[m"):
        return str(int(number * 24 * 60))
    if token.startswith("[s"):
        return str(int(number * 24 * 3600))
    if token in ("am/pm", "a/p"):
        return ("AM" if moment.hour < 12 else "PM") if token == "am/pm" else ("A" if moment.hour < 12 else "P")
    if token.startswith("y"):
        return f"{moment.year % 100:02d}" if len(token) <= 2 else f"{moment.year:04d}"
    if token.startswith("d"):
        return {1: str(moment.day), 2: f"{moment.day:02d}", 3: _DAYS_SHORT[moment.weekday()]}.get(
            len(token), _DAYS_LONG[moment.weekday()])
    if token.startswith("h"):
        hour = (moment.hour % 12 or 12) if twelve else moment.hour
        return str(hour) if len(token) == 1 else f"{hour:02d}"
    if token.startswith("s"):
        return f"{moment.second:02d}" if len(token.split(".")[0]) > 1 else str(moment.second)
    if minutes:
        return str(moment.minute) if len(token) == 1 else f"{moment.minute:02d}"
    return {1: str(moment.month), 2: f"{moment.month:02d}", 3: _MONTHS_SHORT[moment.month - 1],
            5: _MONTHS_LONG[moment.month - 1][0]}.get(len(token), _MONTHS_LONG[moment.month - 1])


_DIGIT_SLOTS: Final = "0#?"


def _render_number(number: Decimal, parts: list[tuple[str, str]], signed: bool) -> str:
    """Nombre avec ses textes, comme Excel : préfixe et suffixe gardés (« € », « EUR », « DT », parenthèses d'un
    négatif), point décimal, sans séparateur de milliers ; « % » multiplie par 100.

    Revue DS5 de la PR #123 : les chiffres remplissent les emplacements du format de droite à gauche. « 0 » est un
    chiffre obligatoire (« 00000 » et 42 -> « 00042 »), « # » n'écrit rien s'il n'y a plus de chiffre, « ? » écrit une
    espace ; un texte placé entre les chiffres reste à sa place (« 000-000 » et 123456 -> « 123-456 ») ; les chiffres
    en trop vont dans le premier emplacement. Côté décimales, « # » final n'écrit pas un zéro final."""
    code = "".join(text if kind == "code" else "\x00" for kind, text in parts)
    literals = iter(text for kind, text in parts if kind == "lit")
    if "%" in code:
        number *= 100
    slots = [i for i, ch in enumerate(code) if ch in _DIGIT_SLOTS]
    if not slots:
        return _fill(code, literals) or _general(number)
    if re.search(r"[eE][+-]", code):
        return _general(number)  # notation scientifique : rendue comme la valeur enregistrée
    first, last = slots[0], slots[-1]
    point = code.find(".", first, last + 1)
    int_end = point if point >= 0 else last + 1
    int_code, frac_code = code[first:int_end], code[point + 1:last + 1] if point >= 0 else ""
    decimals = sum(ch in _DIGIT_SLOTS for ch in frac_code)
    value = number.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    negative = value < 0 and signed  # section négative : le signe vient du format, ex. « (12.500) »
    int_digits, _, frac_digits = format(abs(value), "f").partition(".")
    out = [_fill(code[:first], literals), "-" if negative else ""]
    out.append(_int_part(int_code, int_digits.lstrip("0"), literals))
    if point >= 0:
        out.append("." + _frac_part(frac_code, frac_digits, literals))
    out.append(_fill(code[last + 1:], literals))
    return "".join(out)


def _int_part(code: str, digits: str, literals: Any) -> str:
    """Partie entière : chiffres placés de droite à gauche dans les emplacements, textes du format à leur place,
    virgule de milliers non écrite."""
    texts = [next(literals, "") if ch == "\x00" else ch for ch in code]  # textes lus de gauche à droite
    slots = [i for i, ch in enumerate(code) if ch in _DIGIT_SLOTS]
    shown = list(texts)
    remaining = digits
    for k, i in enumerate(reversed(slots)):
        if k == len(slots) - 1 and len(remaining) > 1:  # premier emplacement : reçoit tous les chiffres en trop
            shown[i], remaining = remaining, ""
        elif remaining:
            shown[i], remaining = remaining[-1], remaining[:-1]
        else:
            shown[i] = {"0": "0", "?": " ", "#": ""}[code[i]]
    return "".join(text for i, text in enumerate(shown) if code[i] != ",")


def _frac_part(code: str, digits: str, literals: Any) -> str:
    """Décimales de gauche à droite ; un « # » final n'écrit pas un zéro final, un « ? » final écrit une espace."""
    shown = [next(literals, "") if ch == "\x00" else ch for ch in code]
    slots = [i for i, ch in enumerate(code) if ch in _DIGIT_SLOTS]
    for i, digit in zip(slots, digits, strict=True):
        shown[i] = digit
    for i in reversed(slots):
        if shown[i] != "0" or code[i] == "0":
            break
        shown[i] = "" if code[i] == "#" else " "
    return "".join(text for i, text in enumerate(shown) if code[i] != ",")


def _number_text(raw: str, fmt: _Format, date1904: bool) -> str:
    """Ce qu'Excel affiche pour un nombre enregistré `raw` avec le format `fmt` (revue DS5 de la PR #123)."""
    try:
        number = Decimal(raw)
    except InvalidOperation:
        return raw
    sections = _sections(fmt.code)
    section = sections[0]
    signed = True
    if number < 0 and len(sections) >= 2 and sections[1]:
        section, signed = sections[1], False
    elif number == 0 and len(sections) >= 3 and sections[2]:
        section = sections[2]
    if section.strip().lower() in ("general", "standard", "@", ""):
        return _general(number)
    parts = _literal_parts(section)
    if _is_date(parts):
        return _render_date(number, parts, date1904)
    return _render_number(number, parts, signed)


def _text_of(si: ET.Element) -> str:
    """Texte d'une chaîne partagée ou d'une case « inlineStr » : <t>, ou les <r><t> du texte riche (pas la
    phonétique <rPh>)."""
    direct = si.find(f"{S}t")
    if direct is not None:
        return direct.text or ""
    return "".join(t.text or "" for r in si.findall(f"{S}r") for t in r.findall(f"{S}t"))


def _column(ref: str) -> int:
    match = _CELL_REF.match(ref)
    letters = match.group(1) if match else "A"
    index = 0
    for letter in letters:
        index = index * 26 + ord(letter) - 64
    return index


@dataclass
class _Book:
    shared: list[str]
    formats: list[_Format]
    date1904: bool
    warnings: list[str] = field(default_factory=list)
    formulas_without_value: int = 0
    hidden_rows: int = 0
    hidden_columns: int = 0


def _cell_text(c: ET.Element, book: _Book) -> str:
    kind = c.get("t", "n")
    v = c.find(f"{S}v")
    if kind == "inlineStr":
        inline = c.find(f"{S}is")
        return _text_of(inline) if inline is not None else ""
    if v is None or v.text is None:
        if c.find(f"{S}f") is not None:
            book.formulas_without_value += 1
        return ""
    if kind == "s":
        index = int(v.text)
        return book.shared[index] if 0 <= index < len(book.shared) else ""
    if kind in ("str", "e"):
        return v.text
    if kind == "b":
        return "VRAI" if v.text.strip() == "1" else "FAUX"
    style = int(c.get("s", "0"))
    fmt = book.formats[style] if 0 <= style < len(book.formats) else _Format("general")
    return _number_text(v.text, fmt, book.date1904)


def _hidden_columns(sheet: ET.Element) -> set[int]:
    hidden: set[int] = set()
    cols = sheet.find(f"{S}cols")
    for col in cols.findall(f"{S}col") if cols is not None else []:
        if col.get("hidden") in ("1", "true"):
            hidden.update(range(int(col.get("min", "1")), int(col.get("max", "1")) + 1))
    return hidden


def _read_sheet(sheet: ET.Element, page: int, book: _Book, rows: _Rows) -> None:
    hidden_cols = _hidden_columns(sheet)
    data = sheet.find(f"{S}sheetData")
    for position, row in enumerate(data.findall(f"{S}row") if data is not None else [], start=1):
        number = int(row.get("r", str(position)))
        cells = sorted(((_column(c.get("r", "A1")), c) for c in row.findall(f"{S}c")), key=lambda item: item[0])
        if row.get("hidden") in ("1", "true"):
            if any(_cell_text(c, book) for _, c in cells):
                book.hidden_rows += 1
            continue
        texts = []
        for col, c in cells:
            text = _cell_text(c, book)
            if col in hidden_cols:
                book.hidden_columns += bool(text)
                continue
            texts.append(text)
        rows.add(page, number, texts)


def _xml(archive: zipfile.ZipFile, name: str) -> ET.Element:
    try:
        info = archive.getinfo(name)
    except KeyError as exc:
        raise TableurError(f"{name} manquant.") from exc
    if info.file_size > MAX_XML_BYTES:
        raise TableurError(f"{name} : partie trop grosse une fois décompressée ({info.file_size} octets).")
    try:
        return ET.fromstring(archive.read(name))
    except ET.ParseError as exc:
        raise TableurError(f"{name} : XML invalide ({exc}).") from exc


def _sheet_paths(archive: zipfile.ZipFile, workbook: ET.Element) -> list[tuple[str, str, bool]]:
    """(nom, chemin de la partie, masquée) de chaque feuille, dans l'ordre du classeur."""
    rels = _xml(archive, "xl/_rels/workbook.xml.rels")
    targets = {rel.get("Id"): rel.get("Target", "") for rel in rels.findall(f"{PKG}Relationship")}
    sheets = workbook.find(f"{S}sheets")
    found = []
    for sheet in sheets.findall(f"{S}sheet") if sheets is not None else []:
        target = targets.get(sheet.get(f"{R}id"), "")
        path = target.lstrip("/") if target.startswith("/") else str(PurePosixPath("xl") / target)
        found.append((sheet.get("name", ""), path, sheet.get("state", "visible") != "visible"))
    return found


def read_xlsx(path: Path, document_id: str | None = None) -> IntermediateDocument:
    """Lit un XLSX (ce qu'Excel affiche, feuilles visibles). Lève `TableurError` si le fichier n'est pas lisible."""
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise TableurError(f"{path.name} : ce n'est pas une archive XLSX ({exc}).") from exc
    with archive:
        names = set(archive.namelist())
        workbook = _xml(archive, "xl/workbook.xml")
        pr = workbook.find(f"{S}workbookPr")
        shared = ([_text_of(si) for si in _xml(archive, "xl/sharedStrings.xml").findall(f"{S}si")]
                  if "xl/sharedStrings.xml" in names else [])
        book = _Book(shared=shared, formats=_styles(_xml(archive, "xl/styles.xml") if "xl/styles.xml" in names
                                                   else None),
                     date1904=pr is not None and pr.get("date1904") in ("1", "true"))
        rows = _Rows()
        hidden_sheets: list[str] = []
        page = 0
        for name, part, hidden in _sheet_paths(archive, workbook):
            if hidden:
                hidden_sheets.append(name)
                continue
            if part not in names:
                continue  # feuille de graphique ou partie absente : rien à lire
            page += 1
            rows.add(page, 0, [name])
            _read_sheet(_xml(archive, part), page, book, rows)

    warnings: list[str] = []
    if hidden_sheets:
        warnings.append(f"Feuille(s) masquée(s) non lue(s) : {', '.join(hidden_sheets)}.")
    if book.hidden_rows or book.hidden_columns:
        warnings.append(f"{book.hidden_rows} rangée(s) et {book.hidden_columns} case(s) de colonnes masquées non "
                        "lues : seul ce qu'Excel affiche est lu.")
    if book.formulas_without_value:
        warnings.append(f"{book.formulas_without_value} formule(s) sans valeur enregistrée : non lues (ouvrir et "
                        "enregistrer le fichier dans Excel pour les calculer).")
    return _document(path, document_id, XLSX_READER, rows, max(page, 1), warnings)


# ------------------------------------------------------------------ CSV


def _decode(data: bytes) -> tuple[str, list[str]]:
    try:
        return data.decode("utf-8-sig"), []
    except UnicodeDecodeError:
        return data.decode("cp1256", errors="replace"), [
            "CSV non encodé en UTF-8 : lu en Windows-1256 (arabe et français). Vérifier les accents et l'arabe."]


_DELIMITERS: Final = (";", "\t", "|", ",")  # « ; » d'abord : exports français, où la virgule est décimale


def _delimiter(text: str) -> str:
    """Séparateur qui donne le même nombre de cases (au moins deux) sur les premières rangées non vides ; sinon
    celui qui apparaît le plus ; « ; » par défaut. (Le Sniffer de Python se trompe sur un CSV d'une ligne.)"""
    lines = [line for line in text.splitlines() if line.strip()][:20]
    for delimiter in _DELIMITERS:
        widths = {len(next(csv.reader([line], delimiter=delimiter))) for line in lines}
        if len(widths) == 1 and widths.pop() > 1:
            return delimiter
    counts = {d: sum(line.count(d) for line in lines) for d in _DELIMITERS}
    best = max(_DELIMITERS, key=lambda d: counts[d])
    return best if counts[best] else ";"


def read_csv(path: Path, document_id: str | None = None) -> IntermediateDocument:
    """Lit un CSV : une ligne par rangée non vide, cases recopiées telles qu'écrites."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise TableurError(f"{path.name} : lecture impossible ({exc}).") from exc
    if b"\x00" in data[:4096]:
        raise TableurError(f"{path.name} : ce n'est pas un fichier texte (UTF-16 ou binaire).")
    text, warnings = _decode(data)
    rows = _Rows()
    try:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text))
        for number, record in enumerate(reader, start=1):
            rows.add(1, number, record)
    except csv.Error as exc:
        raise TableurError(f"{path.name} : CSV illisible ({exc}).") from exc
    return _document(path, document_id, CSV_READER, rows, 1, warnings)


# ------------------------------------------------------------------ commun


def _document(path: Path, document_id: str | None, reader: str, rows: _Rows, n_pages: int,
              warnings: list[str]) -> IntermediateDocument:
    if rows.truncated:
        warnings.append(f"Plus de {MAX_ROWS} rangées non vides : la suite n'est pas lue.")
    kept = [(p, n, t) for p, n, t in rows.items if not is_unreadable_line(t)]
    if len(kept) < len(rows.items):
        warnings.append(f"{len(rows.items) - len(kept)} rangée(s) illisible(s) (caractères sans code) : non lues.")
    pages = []
    for number in range(1, n_pages + 1):
        lines = [TextLine(line_id=f"p{number}_l{n}", page=number, text=t, bbox=None, confidence=1.0,
                          source="natif", language=detect_language(t))
                 for p, n, t in kept if p == number]
        pages.append(PageContent(page=number, width=0.0, height=0.0, kind="texte" if lines else "vide", lines=lines))
    return IntermediateDocument(document_id=document_id or path.stem, file_name=path.name, page_count=n_pages,
                                reader=reader, pages=pages, warnings=warnings)


def read_tableur(path: Path, document_id: str | None = None) -> IntermediateDocument:
    """XLSX ou CSV, selon l'extension."""
    return read_xlsx(path, document_id) if path.suffix.lower() == ".xlsx" else read_csv(path, document_id)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Lit un XLSX ou un CSV (représentation intermédiaire DS3).")
    parser.add_argument("fichier", type=Path)
    args = parser.parse_args(argv)
    doc = read_tableur(args.fichier)
    print(doc.full_text())
    for warning in doc.warnings:
        print(f"! {warning}")


if __name__ == "__main__":
    main()

