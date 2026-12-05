"""Lecteur de DOCX (partie B, D45) : texte d'un document Word -> représentation intermédiaire.

Un DOCX est une archive ZIP de fichiers XML. Le texte y est déjà « natif » : il est lu tel quel (confiance 1.0),
sans OCR et sans dépendance supplémentaire (zipfile et xml.etree de Python).

Ce qui est lu, dans l'ordre du document :
- les paragraphes du corps, une ligne par paragraphe (un retour à la ligne manuel coupe la ligne) ;
- les tableaux : **une ligne par rangée**, les cases séparées par deux espaces, comme les colonnes d'un PDF
  (« Salaire de base  641,013 ») ; un tableau dans une case est lu avec la case ;
- les zones de texte (une seule fois, sans la copie de secours que Word y ajoute) ;
- les en-têtes en tête de la page 1, les pieds de page à la fin, chaque texte une seule fois : seulement ceux que
  Word affiche (référencés par les sections actuelles, avec l'héritage entre sections et les conditions des types
  `first` et `even`) ; une partie orpheline, inactive ou référencée par d'anciennes propriétés de section n'est
  jamais lue (revue DS4 de la PR #121).

Ce qui n'est pas lu :
- le texte **supprimé en suivi des modifications** (w:del, w:moveFrom), zones de texte comprises : il n'est plus
  dans le document ; le texte inséré l'est ;
- le texte **masqué** (w:vanish) : Word ne l'affiche pas ;
- les codes de champ (w:instrText) : seul le résultat affiché compte ;
- les images : elles sont comptées et signalées par un avertissement (pas d'OCR des images d'un DOCX).

Pages et positions. Un DOCX n'a pas de mise en page fixe : c'est Word qui la calcule à l'affichage. La page est donc
**la page logique** : 1, plus un à chaque saut de page explicite (saut de page manuel, « saut de page avant »). Il n'y a
**pas de bbox** (`None`) : la citation donne la page et le texte exact de la ligne (`excerpt`), ce qui suffit pour
retrouver la clause dans Word.

Usage (depuis la racine du dépôt) :
    python -m src.document_intelligence.reading.docx_natif document.docx
"""

from __future__ import annotations

import argparse
import contextvars
import posixpath
import re
import unicodedata
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final
from xml.etree import ElementTree as ET

from src.document_intelligence.intermediate import (
    IntermediateDocument,
    PageContent,
    TextLine,
    detect_language,
    is_unreadable_line,
)

READER_NAME: Final = "docx_natif-0.1"
ROW_SEPARATOR: Final = "  "  # comme pdf_natif : deux cases d'une rangée, ou une tabulation
_SEP: Final = "\x00"  # marque provisoire du séparateur (pas un espace : survit à la normalisation)
MAX_XML_BYTES: Final = 30 * 1024 * 1024
"""Taille maximale d'une partie XML décompressée : protège contre une archive piégée (« zip bomb »)."""

W: Final = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC: Final = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
A: Final = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
V: Final = "{urn:schemas-microsoft-com:vml}"
R: Final = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG: Final = "{http://schemas.openxmlformats.org/package/2006/relationships}"

DOCUMENT_PART: Final = "word/document.xml"
DOCUMENT_RELS: Final = "word/_rels/document.xml.rels"
STYLES_PART: Final = "word/styles.xml"
_HEADER: Final = re.compile(r"word/header\d*\.xml")
_FOOTER: Final = re.compile(r"word/footer\d*\.xml")
_SPACES: Final = re.compile(r"\s+")
_AR_PRESENTATION: Final = re.compile("[ﭐ-﷿ﹰ-﻿]")

# Sous-arbres jamais lus, dans aucun parcours : texte supprimé ou déplacé ailleurs (suivi des modifications) et copie
# de secours des zones de texte (revue DS1 de la PR #121).
_GONE: Final = frozenset({f"{W}del", f"{W}moveFrom", f"{MC}Fallback"})
# En plus, pour le texte d'un paragraphe : propriétés, codes de champ, et zones de texte (lues à part, comme des
# paragraphes).
_SKIP: Final = _GONE | {f"{W}pPr", f"{W}rPr", f"{W}txbxContent", f"{W}instrText", f"{W}delText"}


class DocxError(ValueError):
    """Fichier qui n'est pas un DOCX lisible (archive cassée, partie manquante, XML invalide ou trop gros)."""


@dataclass
class _Line:
    text: str
    page: int
    confidence: float = 1.0


@dataclass
class _Reader:
    page: int = 1
    lines: list[_Line] = field(default_factory=list)
    breaks_in_cells: int = 0  # sauts de page trouvés dans une case de tableau (revue DS4 de la PR #121)

    def add(self, text: str, confidence: float = 1.0) -> None:
        text = clean_text(text)
        if text:
            self.lines.append(_Line(text, self.page, confidence))

    def new_page(self) -> None:
        if any(line.page == self.page for line in self.lines):
            self.page += 1  # un saut de page en tête de page ne crée pas de page vide


def clean_text(text: str) -> str:
    """Espaces normalisés ; formes de présentation arabes remplacées par les lettres normales (comme pdf_natif)."""
    text = _AR_PRESENTATION.sub(lambda m: unicodedata.normalize("NFKC", m.group()), text)
    text = _SPACES.sub(" ", text.replace("\u00a0", " "))
    return re.sub(rf" ?{_SEP}[ {_SEP}]*", _SEP, text).strip(f" {_SEP}").replace(_SEP, ROW_SEPARATOR)


@dataclass(frozen=True)
class _Styles:
    """Masquage (w:vanish) défini par les styles de word/styles.xml (revue DS4 de la PR #121) : valeur par défaut
    du document, et pour chaque style sa propre valeur ou celle héritée de son style parent (w:basedOn)."""

    default: bool = False
    vanish: dict[str, bool | None] = field(default_factory=dict)
    # Styles déclarés par défaut (w:default="1") : ils s'appliquent sans w:pStyle ni w:rStyle (revue DS4 de la PR
    # #121, 3e contre-revue).
    default_paragraph: str | None = None
    default_character: str | None = None

    @staticmethod
    def read(archive: zipfile.ZipFile) -> _Styles:
        if STYLES_PART not in archive.namelist():
            return _Styles()
        root = _xml(archive, STYLES_PART)
        default = _vanish_of(root.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr"))
        own: dict[str, bool | None] = {}
        parent: dict[str, str] = {}
        defaults: dict[str, str] = {}
        for style in root.findall(f"{W}style"):
            sid = style.get(f"{W}styleId", "")
            if style.get(f"{W}default") in ("1", "true", "on"):
                defaults.setdefault(style.get(f"{W}type", "paragraph"), sid)
            own[sid] = _vanish_of(style.find(f"{W}rPr"))
            based = style.find(f"{W}basedOn")
            if based is not None:
                parent[sid] = based.get(f"{W}val", "")
        resolved: dict[str, bool | None] = {}
        for sid in own:
            seen: set[str] = set()
            cur: str | None = sid
            value: bool | None = None
            while cur is not None and cur not in seen and cur in own:
                seen.add(cur)
                if own[cur] is not None:
                    value = own[cur]
                    break
                cur = parent.get(cur)
            resolved[sid] = value
        return _Styles(default=bool(default), vanish=resolved, default_paragraph=defaults.get("paragraph"),
                       default_character=defaults.get("character"))

    def of(self, style_id: str | None) -> bool | None:
        return self.vanish.get(style_id) if style_id else None


_STYLES: contextvars.ContextVar[_Styles] = contextvars.ContextVar("ds3_docx_styles", default=_Styles())


def _vanish_of(rpr: ET.Element | None) -> bool | None:
    """w:vanish d'un bloc de propriétés : True, False (désactivé explicitement) ou None (non défini)."""
    vanish = rpr.find(f"{W}vanish") if rpr is not None else None
    if vanish is None:
        return None
    return vanish.get(f"{W}val", "true") not in ("0", "false", "off")


def _paragraph_style(p: ET.Element) -> str | None:
    pstyle = p.find(f"{W}pPr/{W}pStyle")
    return pstyle.get(f"{W}val") if pstyle is not None else None


def _hidden(el: ET.Element, pstyle: str | None = None) -> bool:
    """Passage masqué : Word ne l'affiche pas, il n'est pas lu. Ordre de Word : propriété directe du passage, puis
    son style de caractère (w:rStyle, sinon le style de caractère par défaut), puis le style du paragraphe (w:pStyle,
    sinon le style de paragraphe par défaut, w:default="1"), puis la valeur par défaut du document, chaque style avec
    son héritage (w:basedOn) (revue DS4 de la PR #121)."""
    if el.tag != f"{W}r":
        return False
    rpr = el.find(f"{W}rPr")
    direct = _vanish_of(rpr)
    if direct is not None:
        return direct
    styles = _STYLES.get()
    rstyle = rpr.find(f"{W}rStyle") if rpr is not None else None
    run_style = rstyle.get(f"{W}val") if rstyle is not None else styles.default_character
    for value in (styles.of(run_style), styles.of(pstyle or styles.default_paragraph)):
        if value is not None:
            return value
    return styles.default


def _walk(el: ET.Element, pstyle: str | None = None) -> Iterator[ET.Element]:
    """Éléments sous `el`, dans l'ordre du document, sans les sous-arbres de _SKIP ni les passages masqués."""
    for child in el:
        if child.tag in _SKIP or _hidden(child, pstyle):
            continue
        yield child
        yield from _walk(child, pstyle)


def _text_boxes(el: ET.Element, pstyle: str | None = None) -> Iterator[ET.Element]:
    """Zones de texte affichées sous `el` : ni supprimées, ni déplacées, ni masquées, ni copie de secours ; sans
    descendre dans une zone déjà trouvée."""
    for child in el:
        if child.tag in _GONE or _hidden(child, pstyle):
            continue
        if child.tag == f"{W}txbxContent":
            yield child
            continue
        yield from _text_boxes(child, pstyle)


def _paragraph(p: ET.Element, reader: _Reader) -> None:
    ppr = p.find(f"{W}pPr")
    if ppr is not None:
        flag = ppr.find(f"{W}pageBreakBefore")
        if flag is not None and flag.get(f"{W}val", "true") not in ("0", "false", "off"):
            reader.new_page()
    pstyle = _paragraph_style(p)
    parts: list[str] = []
    for el in _walk(p, pstyle):
        if el.tag == f"{W}t":
            parts.append(el.text or "")
        elif el.tag == f"{W}tab":
            parts.append(_SEP)
        elif el.tag == f"{W}noBreakHyphen":
            parts.append("-")
        elif el.tag in (f"{W}br", f"{W}cr"):
            reader.add("".join(parts))
            parts = []
            if el.get(f"{W}type") == "page":
                reader.new_page()
    reader.add("".join(parts))
    for box in _text_boxes(p, pstyle):
        _blocks(box, reader)


def _cell_text(tc: ET.Element) -> tuple[str, int]:
    """Texte d'une case : ses paragraphes (et tableaux imbriqués) mis bout à bout, et le nombre de sauts de page
    qu'elle contient (revue DS4 de la PR #121 : ils ne sont pas perdus, voir _table)."""
    inner = _Reader()
    _blocks(tc, inner)
    breaks = inner.page - 1 + inner.breaks_in_cells
    return " ".join(line.text for line in inner.lines), breaks


_WRAPPERS: Final = frozenset({f"{W}sdt", f"{W}sdtContent", f"{W}customXml", f"{W}ins", f"{W}moveTo"})


def _rows(container: ET.Element) -> Iterator[ET.Element]:
    """Rangées d'un tableau, y compris celles enveloppées dans un contrôle de contenu (w:sdt/w:sdtContent), du XML
    personnalisé ou une insertion suivie (revue DS4 de la PR #121) ; jamais une rangée supprimée ou déplacée
    ailleurs (w:del, w:moveFrom, ou marque de suppression dans w:trPr)."""
    for child in container:
        if child.tag in _GONE:
            continue
        if child.tag == f"{W}tr":
            trpr = child.find(f"{W}trPr")
            if trpr is not None and trpr.find(f"{W}del") is not None:
                continue  # rangée supprimée (suivi des modifications)
            yield child
        elif child.tag in _WRAPPERS:
            yield from _rows(child)


def _cells(tr: ET.Element) -> Iterator[ET.Element]:
    for child in tr:
        if child.tag in _GONE:
            continue
        if child.tag == f"{W}tc":
            yield child
        elif child.tag in _WRAPPERS:
            yield from _cells(child)


def _table(tbl: ET.Element, reader: _Reader) -> None:
    """Une ligne par rangée. Une case qui contient un saut de page : la rangée reste une ligne, sur la page où elle
    commence, et la suite du document passe à la page suivante (pagination logique gardée, signalée)."""
    for tr in _rows(tbl):
        read = [_cell_text(tc) for tc in _cells(tr)]
        reader.add(_SEP.join(text for text, _ in read if text))
        breaks = max((n for _, n in read), default=0)
        for _ in range(breaks):
            reader.breaks_in_cells += 1
            reader.new_page()


def _blocks(container: ET.Element, reader: _Reader) -> None:
    """Paragraphes et tableaux d'un conteneur (corps, case, zone de texte, contrôle de contenu), dans l'ordre."""
    for child in container:
        if child.tag == f"{W}p":
            _paragraph(child, reader)
        elif child.tag == f"{W}tbl":
            _table(child, reader)
        elif child.tag in (f"{W}sdt", f"{W}customXml", f"{W}sdtContent", f"{W}ins", f"{W}moveTo"):
            _blocks(child, reader)


def _xml(archive: zipfile.ZipFile, name: str) -> ET.Element:
    info = archive.getinfo(name)
    if info.file_size > MAX_XML_BYTES:
        raise DocxError(f"{name} : partie trop grosse une fois décompressée ({info.file_size} octets).")
    try:
        return ET.fromstring(archive.read(name))
    except ET.ParseError as exc:
        raise DocxError(f"{name} : XML invalide ({exc}).") from exc


def _count_images(root: ET.Element) -> int:
    return sum(1 for el in _walk_all(root) if el.tag in (f"{A}blip", f"{V}imagedata"))


def _walk_all(el: ET.Element, pstyle: str | None = None) -> Iterator[ET.Element]:
    """Éléments affichés (ni supprimés, ni masqués, hors copie de secours) : pour compter les images une fois."""
    for child in el:
        if child.tag in _GONE or _hidden(child, pstyle):
            continue
        yield child
        yield from _walk_all(child, _paragraph_style(child) if child.tag == f"{W}p" else pstyle)


def _hidden_runs(root: ET.Element) -> int:
    """Passages masqués qui portent du texte (hors texte supprimé), masquage hérité des styles compris : signalés,
    jamais lus."""
    count = 0
    stack: list[tuple[ET.Element, str | None]] = [(root, None)]
    while stack:
        el, pstyle = stack.pop()
        for child in el:
            if child.tag in _GONE:
                continue
            if _hidden(child, pstyle) and any(t.text for t in child.iter(f"{W}t")):
                count += 1
                continue
            stack.append((child, _paragraph_style(child) if child.tag == f"{W}p" else pstyle))
    return count


SETTINGS_PART: Final = "word/settings.xml"
_KINDS: Final = ("header", "footer")
_TYPES: Final = ("default", "first", "even")


def _on(el: ET.Element | None) -> bool:
    """Propriété booléenne de WordprocessingML : présente et pas désactivée (w:val = 0, false, off)."""
    return el is not None and el.get(f"{W}val", "true") not in ("0", "false", "off")


def _sections(body: ET.Element) -> list[ET.Element]:
    """Propriétés des sections **actuelles**, dans l'ordre du document : w:sectPr d'un paragraphe (fin de section) et
    w:sectPr final du corps. Les anciennes propriétés gardées par le suivi des modifications (w:sectPrChange,
    w:pPrChange…) et le contenu supprimé ou déplacé ne sont jamais parcourus (revue DS4 de la PR #121)."""
    found: list[ET.Element] = []

    def walk(el: ET.Element) -> None:
        for child in el:
            if child.tag in _GONE or child.tag.endswith("PrChange"):
                continue
            if child.tag == f"{W}sectPr":
                found.append(child)
                continue
            walk(child)

    walk(body)
    return found


@dataclass
class _SideParts:
    """En-têtes et pieds de page actifs (lus), ceux dont l'affichage dépend de la mise en page (lus, signalés), et les
    parties référencées mais jamais affichées (non lues, signalées)."""

    header: list[str] = field(default_factory=list)
    footer: list[str] = field(default_factory=list)
    layout_dependent: list[str] = field(default_factory=list)
    inactive: list[str] = field(default_factory=list)


def _referenced_parts(archive: zipfile.ZipFile, body: ET.Element) -> _SideParts:
    """En-têtes et pieds de page **affichés** par les sections actuelles (w:headerReference / w:footerReference ->
    relation -> partie), dans l'ordre des sections, chaque partie une fois. Règles de Word (revue DS4 de la PR #121) :

    - chaque section reprend, pour chaque type (default, first, even), la référence de la section précédente quand
      elle n'en a pas ;
    - `first` n'est affiché que si la section active la première page distincte (w:titlePg) ;
    - `even` n'est affiché que si le document active les pages paires distinctes (w:evenAndOddHeaders, settings.xml) ;
    - `default` est toujours affiché, sauf sur la première page quand w:titlePg est actif, et sauf sur les pages
      paires quand w:evenAndOddHeaders est actif.

    Sans moteur de rendu, DS3 ne sait pas combien de pages compte une section : un en-tête `default` d'une section
    à première page distincte, ou un en-tête `even`, n'est affiché que si la section a au moins deux pages. Il est lu
    et signalé (« affichage dépendant de la mise en page »). Une partie référencée seulement par un type inactif ou
    par d'anciennes propriétés de section n'est pas lue, et elle est signalée."""
    parts = _SideParts()
    if DOCUMENT_RELS not in archive.namelist():
        return parts
    targets: dict[str, str] = {}
    for rel in _xml(archive, DOCUMENT_RELS).findall(f"{PKG}Relationship"):
        target = rel.get("Target", "")
        if rel.get("TargetMode") == "External" or not target:
            continue
        path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("word", target))
        targets[rel.get("Id", "")] = path
    even_pages = (SETTINGS_PART in archive.namelist()
                  and _on(_xml(archive, SETTINGS_PART).find(f"{W}evenAndOddHeaders")))

    inherited: dict[tuple[str, str], str] = {}
    referenced: set[str] = set()
    for sect in _sections(body):
        for kind in _KINDS:
            for ref in sect.findall(f"{W}{kind}Reference"):
                part_name = targets.get(ref.get(f"{R}id", ""))
                if part_name and part_name in archive.namelist():
                    inherited[(kind, ref.get(f"{W}type", "default"))] = part_name
                    referenced.add(part_name)
        title_page = _on(sect.find(f"{W}titlePg"))
        for kind in _KINDS:
            shown = getattr(parts, kind)
            for kind_type in _TYPES:
                shown_part = inherited.get((kind, kind_type))
                if shown_part is None:
                    continue
                active = kind_type == "default" or (kind_type == "first" and title_page) or (
                    kind_type == "even" and even_pages)
                if not active:
                    continue
                if shown_part not in shown:
                    shown.append(shown_part)
                if (kind_type == "even" or (kind_type == "default" and (title_page or even_pages))) and (
                        shown_part not in parts.layout_dependent):
                    parts.layout_dependent.append(shown_part)
    shown_all = parts.header + parts.footer
    parts.layout_dependent = [p for p in parts.layout_dependent if p in shown_all]
    parts.inactive = sorted(p for p in referenced | _historical_refs(body, targets, archive) if p not in shown_all)
    return parts


def _historical_refs(body: ET.Element, targets: dict[str, str], archive: zipfile.ZipFile) -> set[str]:
    """Parties référencées seulement par d'anciennes propriétés de section (w:sectPrChange) : jamais lues."""
    refs: set[str] = set()
    for change in body.iter():
        if not change.tag.endswith("PrChange"):
            continue
        for kind in _KINDS:
            for ref in change.iter(f"{W}{kind}Reference"):
                path = targets.get(ref.get(f"{R}id", ""))
                if path and path in archive.namelist():
                    refs.add(path)
    return refs


LAYOUT_DEPENDENT_CONFIDENCE: Final = 0.5
"""Confiance des lignes d'un en-tête ou pied de page dont l'affichage dépend de la mise en page de Word (revue DS4
de la PR #121) : sous le seuil 0,90 de DS1, une valeur lue là n'est jamais choisie automatiquement."""


def _side_lines(archive: zipfile.ZipFile, parts: list[str], uncertain: list[str]) -> list[tuple[str, float]]:
    """Lignes des en-têtes (ou pieds de page) référencés, chaque texte une seule fois, avec leur confiance."""
    seen: list[tuple[str, float]] = []
    for name in parts:
        reader = _Reader()
        _blocks(_xml(archive, name), reader)
        confidence = LAYOUT_DEPENDENT_CONFIDENCE if name in uncertain else 1.0
        seen.extend((line.text, confidence) for line in reader.lines if line.text not in [t for t, _ in seen])
    return seen


def read_docx(path: Path, document_id: str | None = None) -> IntermediateDocument:
    """Lit un DOCX et renvoie la représentation intermédiaire (lignes natives, sans bbox).

    Lève `DocxError` si le fichier n'est pas un DOCX lisible.
    """
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise DocxError(f"{path.name} : ce n'est pas une archive DOCX ({exc}).") from exc
    with archive:
        if DOCUMENT_PART not in archive.namelist():
            raise DocxError(f"{path.name} : {DOCUMENT_PART} manquant.")
        root = _xml(archive, DOCUMENT_PART)
        body = root.find(f"{W}body")
        if body is None:
            raise DocxError(f"{path.name} : corps du document manquant.")
        token = _STYLES.set(_Styles.read(archive))
        side = _referenced_parts(archive, body)
        header_parts, footer_parts = side.header, side.footer
        headers = _side_lines(archive, header_parts, side.layout_dependent)
        footers = _side_lines(archive, footer_parts, side.layout_dependent)
        side_roots = [_xml(archive, n) for n in header_parts + footer_parts]
        images = _count_images(body) + sum(_count_images(part) for part in side_roots)
        hidden = _hidden_runs(body) + sum(_hidden_runs(part) for part in side_roots)
        orphans = sorted(n for n in archive.namelist() if (_HEADER.fullmatch(n) or _FOOTER.fullmatch(n))
                         and n not in header_parts + footer_parts and n not in side.inactive)

        reader = _Reader()
        for text, confidence in headers:
            reader.add(text, confidence)
        _blocks(body, reader)
        for text, confidence in footers:
            reader.add(text, confidence)
        _STYLES.reset(token)

    warnings: list[str] = []
    kept = [line for line in reader.lines if not is_unreadable_line(line.text)]
    if len(kept) < len(reader.lines):
        warnings.append(f"{len(reader.lines) - len(kept)} ligne(s) du DOCX illisible(s) (caractères sans code) : "
                        "non lues.")
    if hidden:
        warnings.append(f"{hidden} passage(s) de texte masqué (non affiché par Word) : non lu(s).")
    if orphans:
        warnings.append(f"En-tête(s) ou pied(s) de page non référencé(s) par le document, ignoré(s) : "
                        f"{', '.join(orphans)}.")
    if side.inactive:
        warnings.append("En-tête(s) ou pied(s) de page jamais affiché(s) par Word (type « first » sans première page "
                        "distincte, « even » sans pages paires distinctes, ou anciennes propriétés de section du suivi "
                        f"des modifications), ignoré(s) : {', '.join(side.inactive)}.")
    if side.layout_dependent:
        warnings.append("En-tête(s) ou pied(s) de page lu(s) dont l'affichage dépend de la mise en page calculée par "
                        "Word (seulement à partir de la 2e page de la section, ou seulement sur les pages paires) : "
                        f"{', '.join(side.layout_dependent)}. DS3 ne calcule pas les pages : à vérifier dans Word. "
                        f"Leurs lignes ont la confiance {LAYOUT_DEPENDENT_CONFIDENCE} : une valeur lue là n'est pas "
                        "choisie automatiquement.")
    if reader.breaks_in_cells:
        warnings.append(f"{reader.breaks_in_cells} saut(s) de page dans une case de tableau : la rangée est gardée "
                        "sur la page où elle commence, la suite du document passe à la page suivante.")
    if images:
        warnings.append(f"Le DOCX contient {images} image(s) : elles ne sont pas lues (pas d'OCR des images d'un "
                        "DOCX). Une valeur imprimée seulement dans une image reste absente.")

    n_pages = max((line.page for line in reader.lines), default=1)
    pages: list[PageContent] = []
    for number in range(1, n_pages + 1):
        lines = [line for line in kept if line.page == number]
        pages.append(PageContent(
            page=number, width=0.0, height=0.0,  # pas de mise en page fixe dans un DOCX
            kind="texte" if lines else "vide",
            lines=[TextLine(line_id=f"p{number}_l{k}", page=number, text=line.text, bbox=None,
                            confidence=line.confidence,
                            source="natif", language=detect_language(line.text))
                   for k, line in enumerate(lines, start=1)],
        ))
    return IntermediateDocument(
        document_id=document_id or path.stem, file_name=path.name, page_count=n_pages, reader=READER_NAME,
        pages=pages, warnings=warnings,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Lit le texte d'un DOCX (représentation intermédiaire DS3).")
    parser.add_argument("docx", type=Path)
    args = parser.parse_args(argv)
    doc = read_docx(args.docx)
    print(doc.full_text())
    for warning in doc.warnings:
        print(f"! {warning}")


if __name__ == "__main__":
    main()
