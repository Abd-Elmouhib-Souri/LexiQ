"""Écrit de petits XLSX fictifs (D113), sans dépendance : pour le jeu de référence et les tests du lecteur XLSX.

Une case est une chaîne, un nombre, une date, `None` (case vide) ou une `Cell` pour préciser son format, sa formule ou
le stockage du texte (chaîne partagée ou dans la case).
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Final, Literal
from xml.sax.saxutils import escape, quoteattr

Style = Literal["general", "date", "amount", "percent", "percent2"] | str  # ou tout code de format Excel
_STYLE_INDEX: Final[dict[str, int]] = {"general": 0, "date": 1, "amount": 2, "percent": 3, "percent2": 4}


@dataclass(frozen=True)
class Cell:
    value: str | int | float | Decimal | date | bool | None
    style: Style = "general"
    formula: str | None = None  # avec `value` = dernière valeur calculée (None : jamais calculée)
    inline: bool = False  # texte dans la case (inlineStr) plutôt que chaîne partagée


Value = str | int | float | Decimal | date | Cell | None


@dataclass
class Sheet:
    name: str
    rows: list[list[Value]]
    hidden: bool = False
    hidden_rows: set[int] = field(default_factory=set)  # numéros de rangée (à partir de 1)
    hidden_columns: set[int] = field(default_factory=set)  # numéros de colonne (A = 1)


def _col(index: int) -> str:
    letters = ""
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _cell(ref: str, value: Value, shared: list[str], custom: list[str]) -> str:
    cell = value if isinstance(value, Cell) else Cell(value)
    if isinstance(cell.value, date) and cell.style == "general":
        cell = Cell(cell.value, "date", cell.formula, cell.inline)  # une date a toujours un format de date
    if cell.style not in _STYLE_INDEX and cell.style not in custom:
        custom.append(cell.style)  # format personnalisé : un style de plus (numFmtId 165, 166…)
    s = _STYLE_INDEX.get(cell.style, len(_STYLE_INDEX) + (custom.index(cell.style) if cell.style in custom else 0))
    f = f"<f>{escape(cell.formula)}</f>" if cell.formula else ""
    v = cell.value
    if v is None:
        return f'<c r="{ref}" s="{s}">{f}</c>' if f else ""
    if isinstance(v, bool):
        return f'<c r="{ref}" t="b">{f}<v>{int(v)}</v></c>'
    if isinstance(v, str):
        if cell.formula:
            return f'<c r="{ref}" t="str">{f}<v>{escape(v)}</v></c>'
        if cell.inline:
            return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(v)}</t></is></c>'
        if v not in shared:
            shared.append(v)
        return f'<c r="{ref}" t="s"><v>{shared.index(v)}</v></c>'
    if isinstance(v, date):
        v = (v - date(1899, 12, 30)).days
    return f'<c r="{ref}" s="{s}">{f}<v>{v}</v></c>'


def _sheet_xml(sheet: Sheet, shared: list[str], custom: list[str]) -> str:
    cols = "".join(f'<col min="{c}" max="{c}" width="10" hidden="1"/>' for c in sorted(sheet.hidden_columns))
    rows = []
    for number, row in enumerate(sheet.rows, start=1):
        cells = "".join(_cell(f"{_col(i)}{number}", value, shared, custom) for i, value in enumerate(row, start=1))
        hidden = ' hidden="1"' if number in sheet.hidden_rows else ""
        rows.append(f'<row r="{number}"{hidden}>{cells}</row>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"{'<cols>' + cols + '</cols>' if cols else ''}<sheetData>{''.join(rows)}</sheetData></worksheet>")


def _styles_xml(custom: list[str]) -> str:
    """Styles : les 5 de base, puis un par format personnalisé (numFmtId 165, 166…)."""
    fmts = "".join(f'<numFmt numFmtId="{165 + i}" formatCode={quoteattr(code)}/>' for i, code in enumerate(custom))
    xfs = "".join(f'<xf numFmtId="{165 + i}" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
                  for i in range(len(custom)))
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<numFmts count="{1 + len(custom)}"><numFmt numFmtId="164" formatCode="#,##0.000"/>{fmts}</numFmts>'
        '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/>'
        "</fill></fills>"
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        f'<cellXfs count="{5 + len(custom)}">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
        '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
        '<xf numFmtId="9" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
        '<xf numFmtId="10" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
        f"{xfs}</cellXfs></styleSheet>"
    )


_MAIN: Final = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_REL: Final = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def write_xlsx(sheets: list[Sheet], path: Path) -> Path:
    """Écrit le classeur. Contenu et dates fixes : deux écritures donnent le même fichier."""
    path.parent.mkdir(parents=True, exist_ok=True)
    shared: list[str] = []
    custom: list[str] = []
    parts = {f"xl/worksheets/sheet{i}.xml": _sheet_xml(sheet, shared, custom)
             for i, sheet in enumerate(sheets, start=1)}
    sheet_entries = "".join(
        f'<sheet name={quoteattr(sheet.name)} sheetId="{i}" r:id="rId{i}"'
        f'{" state=" + quoteattr("hidden") if sheet.hidden else ""}/>'
        for i, sheet in enumerate(sheets, start=1))
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                f'xmlns:r="{_REL}"><sheets>{sheet_entries}</sheets></workbook>')
    n = len(sheets)
    rels = "".join(f'<Relationship Id="rId{i}" Type="{_REL}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                   for i in range(1, n + 1))
    rels += (f'<Relationship Id="rId{n + 1}" Type="{_REL}/styles" Target="styles.xml"/>'
             f'<Relationship Id="rId{n + 2}" Type="{_REL}/sharedStrings" Target="sharedStrings.xml"/>')
    strings = "".join(f'<si><t xml:space="preserve">{escape(s)}</t></si>' for s in shared)
    overrides = "".join(f'<Override PartName="/{name}" ContentType="{_MAIN}.worksheet+xml"/>' for name in parts)
    files = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{_MAIN}.sheet.main+xml"/>'
            f'<Override PartName="/xl/styles.xml" ContentType="{_MAIN}.styles+xml"/>'
            f'<Override PartName="/xl/sharedStrings.xml" ContentType="{_MAIN}.sharedStrings+xml"/>'
            f"{overrides}</Types>"),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>'),
        "xl/workbook.xml": workbook,
        "xl/_rels/workbook.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}'
            "</Relationships>"),
        "xl/styles.xml": _styles_xml(custom),
        "xl/sharedStrings.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            f'count="{len(shared)}" uniqueCount="{len(shared)}">{strings}</sst>'),
        **parts,
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 11, 30, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content.encode("utf-8"))
    return path
