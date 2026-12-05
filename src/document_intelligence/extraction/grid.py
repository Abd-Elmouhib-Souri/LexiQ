"""Grille de salaires en live (`extract_wage_grid`, D114) : Gemini localise, le code lit le tableau.

Gemini ne recopie aucun montant de la grille. Il indique seulement :
- le titre, le secteur, la date d'effet, la base légale et l'unité (texte brut et ligne, comme pour les champs) ;
- la ligne des échelons (« Échelon  1  2  3 … ») et, si elle existe, la ligne des anciennetés ;
- pour chaque catégorie : son libellé imprimé et sa ligne.

Le code fait le reste, sans rien deviner :
1. les numéros d'échelon sont lus dans la ligne des échelons, **dans l'ordre où ils sont écrits** (une grille arabe
   peut aller de droite à gauche : l'ordre de la ligne d'échelons et celui des lignes de catégorie sont les mêmes) ;
2. dans chaque ligne de catégorie, les montants (nombres à 3 décimales) sont lus dans le même ordre : le k-ième montant
   va au k-ième échelon. S'il n'y a pas autant de montants que d'échelons, aucun montant de la catégorie n'est rendu
   (`valeur_incoherente`) : une case vide ou mal lue décalerait tous les autres ;
3. chaque montant cite sa ligne ; la grille cite son titre (ou la ligne des échelons) ;
4. une catégorie oubliée ne passe pas pour une grille complète : numéros de catégorie qui ne forment pas la suite
   1, 2, …, n, ou ligne non citée qui ressemble à une ligne de catégorie (au moins deux montants, ou un libellé de
   catégorie suivi d'au moins un montant, même s'il manque des cases) -> avertissement et `complete = false` ;
5. devise (revues DS1 et DS4 de la PR #124) : l'unité n'est « TND/… » que si la ligne de l'unité imprime le dinar
   tunisien. Devise étrangère ou ambiguë sur cette ligne -> unit = null et aucun montant rendu ; devise absente ->
   unit = null, montants gardés, grille incomplète. Une ligne de catégorie qui imprime une autre devise -> aucun
   montant de cette catégorie. Jamais de conversion ; les citations restent.

`complete = true` veut dire « exploitable automatiquement » : toutes les cases lues, aucune catégorie manquante ou
oubliée, unité en dinars établie et date d'effet lue. Sinon `complete = false` et un avertissement dit pourquoi :
DS4 et DS5 ne doivent pas utiliser la grille sans vérification.

Rien n'est complété : un titre, un secteur, une date d'effet, une base légale ou une unité non imprimés valent null.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Final, Literal, cast

from pydantic import BaseModel, ValidationError

from src.document_intelligence.contract.v2.mock import _REFUS
from src.document_intelligence.contract.v2.models import (
    DS3Request,
    DS3Response,
    GradeInfo,
    Refus,
    ResponseMeta,
    WageGrid,
    WageValue,
)
from src.document_intelligence.extraction.assemble import COMPUTED_BY, PIPELINE_VERSION, _Citations, _text
from src.document_intelligence.extraction.gemini import DOCUMENT_IS_DATA, _Raw
from src.document_intelligence.extraction.gemini_call import GeminiError, call_gemini
from src.document_intelligence.extraction.normalize import (
    currency_status,
    normalize_amount,
    normalize_grid_unit,
    normalize_long_date,
    to_latin_digits,
)
from src.document_intelligence.extraction.verify import RawField, canon, verify_field
from src.document_intelligence.intermediate import IntermediateDocument, TextLine

MetadataName = Literal["title", "sector_ar", "legal_basis", "effective_date", "unit"]
"""Métadonnées citées d'une grille (`WageGrid.metadata_citations`)."""
GridUnit = Literal["TND/mois", "TND/heure", "TND/jour"]


def _meta(name: MetadataName, line: Any, value: Any) -> tuple[MetadataName, Any, Any]:
    """Triplet (métadonnée, ligne citée, valeur lue), typé pour `metadata_citations`."""
    return name, line, value


SECTORS_TABLE: Final = Path(__file__).resolve().parents[2] / "shared" / "sectors" / "sectors.v0.json"
# Séparateurs de milliers : espace, point, et les espaces insécables que Word, Excel et les PDF en français mettent
# entre les milliers (U+00A0, fine U+202F, fine U+2009) (revue DS5 de la PR #124).
_THOUSANDS: Final = " .\u00a0\u202f\u2009"
_AMOUNT_CELL: Final = re.compile(rf"(?:\d{{1,3}}(?:[{_THOUSANDS}]\d{{3}})+|\d+)[.,]\d{{3}}")
# Dans une case à espaces simples, seul un séparateur insécable lie les milliers : « 1 275,000 » avec une espace
# insécable est un montant, « 344,500 346,700 » avec une espace ordinaire en fait deux.
_AMOUNT_TOKEN: Final = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:[\u00a0\u202f\u2009]\d{3})+|\d+)[.,]\d{3}(?![\d.,])")
_GRADE: Final = re.compile(r"(?<![\d.,])\d{1,2}(?![\d.,])")
_SENIORITY: Final = re.compile(r"\d+\s*-\s*\d+|\d+\s*\+|\d+")
_CELLS: Final = re.compile(r"\s{2,}")
_CATEGORY_LABEL: Final = re.compile(r"^\s*(?:cat[ée]gorie|cat\.|الصنف|صنف)?\s*\d{1,2}(?![\d.,])", re.IGNORECASE)


# ------------------------------------------------------------------ format imposé à Gemini


class _GridRow(BaseModel):
    category: str | None = None
    line_id: str | None = None


class GeminiGridOutput(BaseModel):
    """Ce que Gemini localise dans une grille de salaires (D114). Aucun montant."""

    has_grid: bool
    title: _Raw
    sector: _Raw
    effective_date: _Raw
    legal_basis: _Raw
    unit: _Raw
    grades_line_id: str | None = None
    seniority_line_id: str | None = None
    rows: list[_GridRow]


GRID_INSTRUCTIONS: Final = """\
Tu aides à lire des grilles de salaires de conventions collectives tunisiennes (en français ou en arabe).
Le document est donné ligne par ligne. Chaque ligne commence par son identifiant entre crochets, ex. [p21_l7].
Une grille est un tableau : une ligne d'échelons (الدرجة), puis une ligne par catégorie (الصنف) avec ses montants.

Renvoie :
- has_grid : true seulement si le document contient une grille de salaires (catégories x échelons avec montants) ;
- title, sector, effective_date, legal_basis, unit : pour chacun, raw = le texte EXACTEMENT comme il est imprimé et
  line_id = sa ligne ; null et null s'il n'est pas imprimé ;
  - title : titre de la grille (ex. « جدول الأجور عدد 2 », « Grille des salaires n° 1 ») ;
  - sector : secteur ou convention collective concernés, tel qu'imprimé ;
  - effective_date : date d'effet seule (ex. « 1 ماي 2010 », « 1er mai 2024 », « 01/05/2024 »), sans les mots autour ;
  - legal_basis : base légale imprimée (ex. « الفصل 43 », « Article 12 ») ;
  - unit : mots qui donnent l'unité des montants (ex. « dinars par mois », « الأجر الشهري ») ;
- grades_line_id : la ligne qui porte les numéros d'échelon ;
- seniority_line_id : la ligne des anciennetés par échelon (ex. « 0-1  1-2  2-4 »), seulement si elle existe ;
- rows : pour chaque catégorie, category = son libellé imprimé (ex. « 1 », « الصنف 3 ») et line_id = la ligne qui
  porte ses montants.

Règles strictes :
1. Ne recopie aucun montant : le code les lit lui-même dans les lignes que tu indiques.
2. Ne devine jamais une ligne : si une catégorie n'a pas de ligne de montants lisible, ne la mets pas.
3. Ne déduis rien : pas de date d'effet tirée de la date de signature, pas de secteur tiré du titre.
4. Une zone marquée « <zone image non lue> » ou « <texte natif illisible> » n'est jamais une ligne de grille.
"""


def build_grid_prompt(doc: IntermediateDocument) -> str:
    return f"{GRID_INSTRUCTIONS}\n{DOCUMENT_IS_DATA}=== DOCUMENT ===\n{doc.full_text()}\n=== FIN ===\n"


def ask_gemini_grid(doc: IntermediateDocument, client: Any | None = None, model: str | None = None) -> GeminiGridOutput:
    """Demande à Gemini où est la grille. Lève GeminiError si l'appel échoue ou si la réponse est hors format."""
    text = call_gemini(build_grid_prompt(doc), GeminiGridOutput, purpose="grille_salaires", client=client, model=model)
    try:
        return GeminiGridOutput.model_validate_json(text)
    except ValidationError as exc:
        raise GeminiError(f"Réponse de Gemini hors format : {exc.error_count()} erreur(s).") from exc


# ------------------------------------------------------------------ lecture du tableau par le code


def amounts_in(text: str) -> list[str]:
    """Montants d'une ligne de grille, dans l'ordre : une case entière (« 1 275,000 »), sinon les nombres à 3
    décimales séparés par des espaces simples (« 344,500 346,700 »). Une espace insécable entre les milliers
    (« 1 275,000 » avec U+00A0 ou U+202F) lie toujours le montant. Les nombres sans décimales (catégorie) sont
    ignorés."""
    found: list[str] = []
    for cell in _CELLS.split(to_latin_digits(text).strip()):
        if _AMOUNT_CELL.fullmatch(cell):
            found.append(cell)
        else:
            found.extend(token for token in re.split(r"[ \t]+", cell) if _AMOUNT_TOKEN.fullmatch(token))
    return found


def thousands_ambiguous(text: str) -> bool:
    """Revue DS5 de la PR #124 : sur une ligne (ou une case) à espaces simples, un petit entier isolé (1 à 3
    chiffres) juste avant un montant peut être le chiffre des milliers (« 1 420,000 » = 1420,000) ou une case à part.
    La ligne est alors ambiguë : rien n'en est lu. Le numéro de catégorie au début de la ligne (« Catégorie 1 »,
    « 1 », « الصنف 1 ») n'est pas compté. Une case entière à doubles espaces (« 1 420,000 ») n'est pas ambiguë."""
    cells = _CELLS.split(to_latin_digits(text).strip())
    for index, cell in enumerate(cells):
        if _AMOUNT_CELL.fullmatch(cell):
            continue
        if index == 0:
            label = _CATEGORY_LABEL.match(cell)
            cell = cell[label.end():] if label else cell
        tokens = [t for t in re.split(r"[ \t]+", cell.strip()) if t]
        for current, following in zip(tokens, tokens[1:], strict=False):
            if re.fullmatch(r"\d{1,3}", current) and _AMOUNT_TOKEN.fullmatch(following):
                return True
    return False


def grades_in(text: str) -> list[int] | None:
    """Numéros d'échelon dans l'ordre écrit ; None s'ils ne sont pas exactement 1, 2, …, n (n ≥ 2), dans un ordre
    quelconque."""
    grades = [int(g) for g in _GRADE.findall(to_latin_digits(text))]
    return grades if len(grades) >= 2 and sorted(grades) == list(range(1, len(grades) + 1)) else None


def _seniority(text: str, n: int) -> list[tuple[str, int | None]] | None:
    tokens = [" ".join(t.split()) for t in _SENIORITY.findall(to_latin_digits(text))]
    if len(tokens) != n:
        return None
    result: list[tuple[str, int | None]] = []
    for token in tokens:
        bounds = re.fullmatch(r"(\d+) ?- ?(\d+)", token)
        duration = int(bounds[2]) - int(bounds[1]) if bounds and int(bounds[2]) > int(bounds[1]) else None
        result.append((token, duration))
    return result


def _category(raw: str) -> int | None:
    numbers = re.findall(r"\d+", to_latin_digits(raw))
    return int(numbers[0]) if len(numbers) == 1 else None


def sector_code(sector: str | None) -> str | None:
    """Code DS2 (table D30) seulement si le secteur imprimé est exactement le libellé arabe ou le titre de la
    convention d'un secteur ; jamais à partir d'un alias."""
    if not sector or not SECTORS_TABLE.is_file():
        return None
    wanted = canon(sector)
    for entry in json.loads(SECTORS_TABLE.read_text(encoding="utf-8"))["sectors"]:
        names = [entry.get("label_ar"), (entry.get("evidence") or {}).get("convention_ar")]
        if any(name and canon(name) == wanted for name in names):
            return entry["ds2_code"]
    return None


_EMPTY_CATEGORY_ROW: Final = re.compile(
    r"^\s*(?:cat[ée]gorie|cat\.|الصنف|صنف)\s*\d{1,2}(?![\d.,])[\s—–\-*/.:|_]*$", re.IGNORECASE)


def _looks_like_a_category_row(text: str) -> bool:
    """Ligne qui a la forme d'une ligne de catégorie : au moins deux montants, ou un libellé de catégorie (« 4 »,
    « Catégorie 4 », « الصنف 4 ») suivi d'au moins un montant, ou (revue DS4 de la PR #124) un libellé de catégorie
    explicite suivi seulement de cases vides ou de tirets (« Catégorie 4 — — »)."""
    latin = to_latin_digits(text)
    amounts = amounts_in(text)
    return (len(amounts) >= 2 or (len(amounts) == 1 and _CATEGORY_LABEL.match(latin) is not None)
            or _EMPTY_CATEGORY_ROW.match(latin) is not None)


def _line(doc: IntermediateDocument, line_id: str | None) -> TextLine | None:
    line = doc.find_line(line_id) if line_id else None
    return line


def _envelope(req: DS3Request, processing_ms: int) -> dict[str, Any]:
    return {"request_id": req.request_id, "case_id": req.case_id, "computed_by": COMPUTED_BY, "mode": "live",
            "operation": req.operation, "card_id": req.context.card_id, "document_id": req.document.document_id,
            "meta": ResponseMeta(pipeline_version=PIPELINE_VERSION, processing_ms=processing_ms)}


def _no_grid(req: DS3Request, processing_ms: int, warnings: list[str]) -> dict[str, Any]:
    refus_code, fr, ar = _REFUS["NO_TABLE_FOUND"]
    return DS3Response(**_envelope(req, processing_ms), status="refus", ds3_code="NO_TABLE_FOUND", citations=[],
                       result=None, refus=Refus(code=refus_code, message_fr=fr, message_ar=ar),
                       warnings=warnings).to_json()


def build_grid_response(req: DS3Request, doc: IntermediateDocument, answer: GeminiGridOutput,
                        processing_ms: int = 0) -> dict[str, Any]:
    """Réponse ds3.v2 d'`extract_wage_grid` à partir de ce que Gemini a localisé (dict JSON)."""
    warnings: list[str] = []
    citations = _Citations(req.document.document_id)

    header = _line(doc, answer.grades_line_id)
    grades = grades_in(header.text) if header is not None else None
    if not answer.has_grid or header is None or grades is None:
        if answer.has_grid:
            warnings.append("Ligne des échelons introuvable ou sans numéros 1, 2, …, n : grille non lue.")
        return _no_grid(req, processing_ms, warnings)

    def text_field(name: str, raw: _Raw) -> tuple[str | None, TextLine | None]:
        check = verify_field(name, RawField(raw=raw.raw, line_id=raw.line_id), doc)
        warnings.extend(check.warnings)
        return (_text(check.raw) if check.raw else None), check.line

    title, title_line = text_field("title", answer.title)
    sector, sector_line = text_field("sector", answer.sector)
    legal_basis, legal_line = text_field("legal_basis", answer.legal_basis)
    raw_date, date_line = text_field("effective_date", answer.effective_date)
    raw_unit, unit_line = text_field("unit", answer.unit)
    effective_date = normalize_long_date(raw_date) if raw_date else None
    if raw_date and effective_date is None:
        warnings.append(f"effective_date : « {raw_date} » imprimé mais non convertible, valeur non renvoyée.")
    if effective_date is None:
        warnings.append("Date d'effet non lue : vérifier auprès de DS2 la période d'application de cette grille.")
    unit = normalize_grid_unit(raw_unit) if raw_unit else None
    # Revue DS4 de la PR #124 : la devise est contrôlée indépendamment de la périodicité, sur la ligne de l'unité, la
    # ligne du titre et la ligne des échelons. Une devise étrangère ou ambiguë, ou des millimes, imprimés sur l'une
    # d'elles : aucun montant rendu, même si l'unité n'est pas reconnue (« EUR », « millimes », « EUR par mois et
    # par heure »).
    foreign_grid = False
    # Revue DS4 de la PR #124 (3e contre-revue) : une déclaration monétaire que Gemini n'a pas localisée compte
    # aussi. Toutes les lignes du document sont lues, sauf les lignes de catégorie citées (contrôlées une par une).
    cited_rows = {row.line_id for row in answer.rows}
    others = [line for page in doc.pages for line in page.lines if line.line_id not in cited_rows]
    for meta_line in (x for x in (unit_line, title_line, header, *others) if x is not None):
        status = currency_status(meta_line.text)
        if status in ("etrangere", "millimes"):
            unit, foreign_grid = None, True
            what = ("millimes (sous-unité du dinar) imprimés" if status == "millimes"
                    else "devise autre que le dinar tunisien, ou ambiguë, imprimée")
            warnings.append(f"Unité : {what} sur la ligne {meta_line.line_id} : unit = null et aucun montant rendu "
                            "(aucune conversion).")
            break
    if foreign_grid:
        pass
    elif unit is None:
        warnings.append("Unité des montants non imprimée ou ambiguë : unit = null (aucune unité supposée).")
    elif unit_line is None or currency_status(unit_line.text) != "tnd":
        unit = None
        warnings.append(f"Unité : aucun dinar tunisien imprimé sur la ligne de l'unité ({raw_unit}) : devise non "
                        "établie, unit = null, grille incomplète (montants gardés tels qu'imprimés, à confirmer).")

    seniority_line = _line(doc, answer.seniority_line_id)
    seniority = _seniority(seniority_line.text, len(grades)) if seniority_line is not None else None
    if seniority_line is not None and seniority is None:
        warnings.append(f"Ligne des anciennetés {seniority_line.line_id} : pas une ancienneté par échelon, ignorée.")
    by_grade = dict(zip(grades, seniority, strict=True)) if seniority else {}
    grade_infos = [GradeInfo(grade=g, seniority=by_grade.get(g, (None, None))[0],
                             duration_years=by_grade.get(g, (None, None))[1]) for g in sorted(grades)]

    values: list[WageValue] = []
    seen: set[int] = set()
    row_lines: set[str] = set()
    for row in answer.rows:
        check = verify_field(f"catégorie « {row.category} »", RawField(raw=row.category, line_id=row.line_id), doc)
        warnings.extend(check.warnings)
        if check.line is None or check.raw is None:
            continue
        category = _category(check.raw)
        if category is None:
            warnings.append(f"Catégorie « {check.raw} » : pas un numéro de catégorie, ligne ignorée.")
            continue
        if category in seen:
            warnings.append(f"Catégorie {category} citée deux fois : seule la première ligne est gardée.")
            continue
        seen.add(category)
        line = check.line
        row_lines.add(line.line_id)
        cited = citations.cite(line)
        amounts = amounts_in(line.text)
        row_status = currency_status(line.text)
        if foreign_grid or row_status in ("etrangere", "millimes"):
            if not foreign_grid:
                what = ("millimes (sous-unité du dinar)" if row_status == "millimes"
                        else "devise autre que le dinar tunisien, ou ambiguë,")
                warnings.append(f"Catégorie {category} : {what} imprimée sur la ligne {line.line_id} : aucun montant "
                                "rendu (aucune conversion).")
            values.extend(WageValue(category=category, grade=g, amount=None, confidence=line.confidence,
                                    unreadable_reason="valeur_incoherente", citation_id=cited) for g in grades)
            continue
        if thousands_ambiguous(line.text):
            warnings.append(f"Catégorie {category} : ligne {line.line_id} ambiguë, un petit nombre colle à un montant "
                            "(« 1 420,000 » : 1420,000 ou deux cases ?) : aucun montant rendu, grille incomplète.")
            values.extend(WageValue(category=category, grade=g, amount=None, confidence=line.confidence,
                                    unreadable_reason="valeur_incoherente", citation_id=cited) for g in grades)
            continue
        if len(amounts) != len(grades):
            warnings.append(f"Catégorie {category} : {len(amounts)} montant(s) lu(s) pour {len(grades)} échelons "
                            f"(ligne {line.line_id}) : aucun montant rendu, pour ne pas les décaler.")
            values.extend(WageValue(category=category, grade=g, amount=None, confidence=line.confidence,
                                    unreadable_reason="valeur_incoherente", citation_id=cited) for g in grades)
            continue
        for grade, printed in zip(grades, amounts, strict=True):
            amount = normalize_amount(printed)
            values.append(WageValue(category=category, grade=grade, amount=amount, confidence=line.confidence,
                                    unreadable_reason=None if amount else "valeur_incoherente", citation_id=cited))

    if not values or (not foreign_grid and not any(value.amount for value in values)):
        warnings.append("Aucun montant de grille lu.")
        return _no_grid(req, processing_ms, warnings)

    # Revue DS5 de la PR #124 : une catégorie oubliée par Gemini ne doit pas donner une grille « complète ».
    missing = sorted(set(range(1, max(seen) + 1)) - seen)
    if missing:
        warnings.append(f"Catégorie(s) absente(s) de la suite 1 à {max(seen)} : {', '.join(map(str, missing))} ; "
                        "grille incomplète.")
    # Revue DS4 de la PR #124 : une ligne oubliée peut avoir une case vide ; on la repère à sa forme (au moins deux
    # montants, ou un libellé de catégorie suivi d'un montant), sans rien en lire.
    skip = {header.line_id} | ({seniority_line.line_id} if seniority_line is not None else set())
    forgotten = [line.line_id for page in doc.pages for line in page.lines
                 if line.line_id not in row_lines | skip and _looks_like_a_category_row(line.text)]
    if forgotten:
        warnings.append(f"Ligne(s) {', '.join(forgotten)} : ligne de grille non lue comme catégorie (montants, ou "
                        "libellé de catégorie et montant) : catégorie oubliée ? Grille incomplète, rien n'en est lu.")

    values.sort(key=lambda v: (v.category, v.grade))
    # Revue DS4 de la PR #124 : chaque métadonnée lue garde sa ligne parmi les citations, et la grille dit laquelle.
    metadata_citations: dict[MetadataName, str] = {name: citations.cite(line) for name, line, value in (
        _meta("title", title_line, title), _meta("sector_ar", sector_line, sector),
        _meta("legal_basis", legal_line, legal_basis), _meta("effective_date", date_line, effective_date),
        _meta("unit", unit_line, unit)) if line is not None and value}
    grid_line = title_line or header
    grid = WageGrid(
        title=title, sector_ar=sector, sector_code=sector_code(sector), effective_date=effective_date,
        unit=cast(GridUnit | None, unit),
        legal_basis=legal_basis, citation_id=citations.cite(grid_line),
        complete=(all(v.amount for v in values) and not missing and not forgotten and unit is not None
                  and effective_date is not None),
        grades=grade_infos, values=values, metadata_citations=metadata_citations or None,
        note=None,
    )
    citations.cite(header)
    warnings.append("Grille lue dans le document : vérifier auprès de DS2 qu'elle est toujours en vigueur.")
    return DS3Response(**_envelope(req, processing_ms), status="ok", refus=None,
                       citations=list(citations.by_id.values()), result=grid,
                       warnings=doc.warnings + warnings).to_json()
