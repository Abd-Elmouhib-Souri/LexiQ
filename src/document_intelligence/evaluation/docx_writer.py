"""Écrit de petits DOCX fictifs (D45), sans dépendance : pour le jeu de référence et les tests du lecteur DOCX.

Un paragraphe est une liste de morceaux :
- une chaîne : du texte ;
- `Deleted("…")` / `Inserted("…")` : texte supprimé / inséré en suivi des modifications ;
- `TAB`, `BREAK` (retour à la ligne manuel), `PAGE` (saut de page) ;
- `TextBox([...])` : zone de texte (avec la copie de secours que Word écrit aussi) ;
- `IMAGE` : une image (seulement pour les tests : aucune image n'est jointe à l'archive).

Les blocs du corps sont des `Para` et des `Table` (rangées -> cases -> paragraphes).
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final
from xml.sax.saxutils import escape

NS: Final = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:v="urn:schemas-microsoft-com:vml" mc:Ignorable="wps"'
)


@dataclass(frozen=True)
class Deleted:
    text: str


@dataclass(frozen=True)
class Inserted:
    text: str


@dataclass(frozen=True)
class _Mark:
    name: str


TAB: Final = _Mark("tab")
BREAK: Final = _Mark("br")
PAGE: Final = _Mark("page")
IMAGE: Final = _Mark("image")

@dataclass
class TextBox:
    paras: list[Para]


Piece = str | Deleted | Inserted | _Mark | TextBox


@dataclass
class Para:
    pieces: list[Piece]
    page_break_before: bool = False
    rtl: bool = False


@dataclass
class Table:
    rows: list[list[list[Para]]]  # rangée -> case -> paragraphes


Block = Para | Table


@dataclass
class DocxSpec:
    body: list[Block]
    header: list[Para] = field(default_factory=list)
    footer: list[Para] = field(default_factory=list)


def P(*pieces: Piece, page_break_before: bool = False, rtl: bool = False) -> Para:
    return Para(list(pieces), page_break_before, rtl)


def row(*cells: str) -> list[list[Para]]:
    """Rangée de tableau dont chaque case contient un paragraphe de texte simple."""
    return [[P(text)] for text in cells]


def _t(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def _piece(piece: Piece) -> str:
    if isinstance(piece, str):
        return _t(piece)
    if isinstance(piece, Deleted):
        return (f'<w:del w:id="1" w:author="RH" w:date="2026-03-20T00:00:00Z"><w:r><w:delText xml:space="preserve">'
                f'{escape(piece.text)}</w:delText></w:r></w:del>')
    if isinstance(piece, Inserted):
        return f'<w:ins w:id="2" w:author="RH" w:date="2026-03-20T00:00:00Z">{_t(piece.text)}</w:ins>'
    if isinstance(piece, TextBox):
        inner = "".join(_para(p) for p in piece.paras)
        return ('<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wp:anchor><a:graphic><a:graphicData>'
                f'<wps:wsp><wps:txbx><w:txbxContent>{inner}</w:txbxContent></wps:txbx></wps:wsp>'
                '</a:graphicData></a:graphic></wp:anchor></w:drawing></mc:Choice><mc:Fallback><w:pict><v:shape>'
                f'<v:textbox><w:txbxContent>{inner}</w:txbxContent></v:textbox></v:shape></w:pict></mc:Fallback>'
                '</mc:AlternateContent></w:r>')
    if piece is IMAGE:
        return ('<w:r><w:drawing><wp:inline><a:graphic><a:graphicData><a:blip r:embed="rIdImage"/></a:graphicData>'
                '</a:graphic></wp:inline></w:drawing></w:r>')
    if piece is PAGE:
        return '<w:r><w:br w:type="page"/></w:r>'
    return f"<w:r><w:{piece.name}/></w:r>"


def _para(p: Para) -> str:
    props = ("<w:pageBreakBefore/>" if p.page_break_before else "") + ("<w:bidi/>" if p.rtl else "")
    ppr = f"<w:pPr>{props}</w:pPr>" if props else ""
    return f"<w:p>{ppr}{''.join(_piece(x) for x in p.pieces)}</w:p>"


def _table(t: Table) -> str:
    rows = "".join(
        "<w:tr>" + "".join(f"<w:tc>{''.join(_para(p) for p in cell) or '<w:p/>'}</w:tc>" for cell in r) + "</w:tr>"
        for r in t.rows
    )
    return f"<w:tbl><w:tblPr/>{rows}</w:tbl>"


def _block(b: Block) -> str:
    return _para(b) if isinstance(b, Para) else _table(b)


_CONTENT_TYPES: Final = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "{overrides}</Types>"
)
_PART_TYPE: Final = "application/vnd.openxmlformats-officedocument.wordprocessingml.{kind}+xml"
_ROOT_RELS: Final = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/></Relationships>'
)
_REL: Final = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def write_docx(spec: DocxSpec, path: Path) -> Path:
    """Écrit le DOCX. Contenu et dates fixes : deux écritures donnent le même fichier."""
    path.parent.mkdir(parents=True, exist_ok=True)
    refs, rels = "", ""
    parts: dict[str, str] = {}
    for kind, paras in (("header", spec.header), ("footer", spec.footer)):
        if paras:
            rid = f"rId{kind.capitalize()}"
            refs += f'<w:{kind}Reference w:type="default" r:id="{rid}"/>'
            rels += f'<Relationship Id="{rid}" Type="{_REL}/{kind}" Target="{kind}1.xml"/>'
            tag = "hdr" if kind == "header" else "ftr"
            parts[f"word/{kind}1.xml"] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:{tag} {NS}>'
                                          f"{''.join(_para(p) for p in paras)}</w:{tag}>")
    body = "".join(_block(b) for b in spec.body)
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{body}'
                f'<w:sectPr>{refs}<w:pgSz w:w="11906" w:h="16838"/></w:sectPr></w:body></w:document>')
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}'
                "</Relationships>")
    overrides = "".join(f'<Override PartName="/{name}" ContentType="{_PART_TYPE.format(kind=name[5:11])}"/>'
                        for name in parts)
    files = {"[Content_Types].xml": _CONTENT_TYPES.format(overrides=overrides), "_rels/.rels": _ROOT_RELS,
             "word/document.xml": document,
             "word/_rels/document.xml.rels": doc_rels, **parts}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 11, 30, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content.encode("utf-8"))
    return path
