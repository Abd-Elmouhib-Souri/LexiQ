"""Reconstruction des tableaux scannés, cellule par cellule (partie A).

À partir des lignes OCR d'une page (idéalement déjà coupées en colonnes par D118,
option DS3_OCR_COLONNES=1), on repère les blocs tabulaires et on construit des objets
Table / TableCell du format ds3.inter.v1 :

1. rangées : les lignes qui se recouvrent verticalement forment une rangée ;
2. bloc tabulaire : au moins MIN_ROWS rangées consécutives, proches verticalement,
   qui ont chacune au moins 2 morceaux ;
3. colonnes : les intervalles horizontaux [x0, x1] des morceaux qui se recouvrent forment une colonne ;
4. cellules : chaque morceau va dans la colonne la plus proche ; deux morceaux dans la
   même case sont joints (texte dans l'ordre de lecture, confiance = minimum) ;
   une case sans morceau reste text=None, confidence=0.0 : on ne devine pas.

Les lignes OCR ne sont pas modifiées : les tableaux s'ajoutent à côté (page.tables).
Module autonome, non branché dans ocr.py (D119).
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import Final

from src.document_intelligence.intermediate import BBox, PageContent, Table, TableCell, TextLine

MIN_ROWS: Final = 2
"""Nombre minimal de rangées pour parler de tableau."""

MIN_COLS: Final = 2
"""Nombre minimal de colonnes pour parler de tableau."""

ROW_GAP_FACTOR: Final = 2.5
"""Deux rangées d'un même tableau sont séparées de moins de 2,5 hauteurs de ligne."""

COL_GAP_FACTOR: Final = 1.5
"""Facteur de tolérance entre intervalles de colonnes (tolérance = 0,2 × 1,5 hauteur de ligne)."""

MIN_FILL: Final = 0.5
"""Un bloc est un tableau seulement si au moins la moitié de ses cases sont remplies."""


@dataclass
class _Rangee:
    lignes: list[TextLine]
    y0: float
    y1: float


def _bb(ligne: TextLine) -> BBox:
    """Bbox d'une ligne OCR (toujours présente : `detecter_tableaux` écarte les lignes sans bbox)."""
    assert ligne.bbox is not None
    return ligne.bbox


def _hauteur(ligne: TextLine) -> float:
    return max(1.0, _bb(ligne)[3] - _bb(ligne)[1])


def _union(boites: list[tuple[float, float, float, float]]) -> tuple[float, float, float, float]:
    return (
        min(b[0] for b in boites),
        min(b[1] for b in boites),
        max(b[2] for b in boites),
        max(b[3] for b in boites),
    )


def _rangees(lignes: list[TextLine]) -> list[_Rangee]:
    """Regroupe les lignes qui se recouvrent verticalement d'au moins la moitié."""
    rangees: list[_Rangee] = []
    for ligne in sorted(lignes, key=lambda x: (_bb(x)[1], _bb(x)[0])):
        y0, y1 = _bb(ligne)[1], _bb(ligne)[3]
        if rangees:
            r = rangees[-1]
            recouvrement = min(y1, r.y1) - max(y0, r.y0)
            if recouvrement >= 0.5 * min(y1 - y0, r.y1 - r.y0):
                r.lignes.append(ligne)
                r.y0, r.y1 = min(r.y0, y0), max(r.y1, y1)
                continue
        rangees.append(_Rangee([ligne], y0, y1))
    return rangees


def _blocs(rangees: list[_Rangee], h: float) -> list[list[_Rangee]]:
    """Suites de rangées à au moins 2 morceaux, proches verticalement."""
    blocs: list[list[_Rangee]] = []
    courant: list[_Rangee] = []
    for r in rangees:
        multi = len(r.lignes) >= 2
        proche = bool(courant) and (r.y0 - courant[-1].y1) <= ROW_GAP_FACTOR * h
        if multi and (not courant or proche):
            courant.append(r)
            continue
        if len(courant) >= MIN_ROWS:
            blocs.append(courant)
        courant = [r] if multi else []
    if len(courant) >= MIN_ROWS:
        blocs.append(courant)
    return blocs


def _colonnes(bloc: list[_Rangee], h: float) -> list[tuple[float, float]]:
    """Intervalles horizontaux [x0, x1] des colonnes, triés de gauche à droite.

    Deux morceaux sont dans la même colonne si leurs intervalles [x0, x1] se recouvrent
    (fusion de proche en proche) : marche pour les textes alignés à gauche, à droite ou centrés.
    Une petite tolérance (COL_GAP_FACTOR × 0,2 hauteur) absorbe le bruit de la détection.
    """
    tolerance = 0.2 * COL_GAP_FACTOR * h
    intervalles = sorted((_bb(x)[0], _bb(x)[2]) for r in bloc for x in r.lignes)
    colonnes: list[list[float]] = [list(intervalles[0])]
    for x0, x1 in intervalles[1:]:
        if x0 <= colonnes[-1][1] + tolerance:
            colonnes[-1][1] = max(colonnes[-1][1], x1)
        else:
            colonnes.append([x0, x1])
    return [(c[0], c[1]) for c in colonnes]


def _colonne_de(ligne: TextLine, colonnes: list[tuple[float, float]]) -> int:
    """Colonne qui recouvre le plus le morceau (la plus proche s'il n'y en a aucune)."""
    x0, x1 = _bb(ligne)[0], _bb(ligne)[2]

    def recouvrement(k: int) -> float:
        a, b = colonnes[k]
        return min(x1, b) - max(x0, a)

    return max(range(len(colonnes)), key=recouvrement)


def _droite_a_gauche(bloc: list[_Rangee]) -> bool:
    """Tableau arabe si les morceaux arabes l'emportent sur les français.

    Même règle que ocr.group_rows : les montants seuls (langue « inconnu ») ne comptent pas,
    sinon un tableau arabe « libellé | montant » serait lu de gauche à droite.
    """
    langues = [x.language for r in bloc for x in r.lignes]
    return langues.count("ar") > langues.count("fr")


def _table(bloc: list[_Rangee], h: float, page: int, numero: int) -> Table | None:
    colonnes = _colonnes(bloc, h)
    if len(colonnes) < MIN_COLS:
        return None
    rtl = _droite_a_gauche(bloc)
    ordre = list(range(len(colonnes)))
    if rtl:
        ordre.reverse()  # col 0 = colonne la plus à droite pour un tableau arabe
    indice = {pos: k for k, pos in enumerate(ordre)}

    cases: dict[tuple[int, int], list[TextLine]] = {}
    for i, r in enumerate(bloc):
        for ligne in r.lignes:
            pos = _colonne_de(ligne, colonnes)
            cases.setdefault((i, indice[pos]), []).append(ligne)

    n_rows, n_cols = len(bloc), len(colonnes)
    if len(cases) < MIN_FILL * n_rows * n_cols:
        return None

    cellules: list[TableCell] = []
    for i, r in enumerate(bloc):
        for j in range(n_cols):
            morceaux = cases.get((i, j))
            if morceaux:
                morceaux = sorted(morceaux, key=lambda x: _bb(x)[0], reverse=rtl)
                cellules.append(
                    TableCell(
                        row=i,
                        col=j,
                        text=" ".join(x.text for x in morceaux),
                        bbox=_union([_bb(x) for x in morceaux]),
                        confidence=min(x.confidence for x in morceaux),
                    )
                )
            else:
                a, b = colonnes[ordre[j]]
                cellules.append(
                    TableCell(row=i, col=j, text=None, bbox=(a, r.y0, b, r.y1),
                              confidence=0.0)
                )
    return Table(
        table_id=f"p{page}_t{numero}",
        page=page,
        bbox=_union([c.bbox for c in cellules]),
        n_rows=n_rows,
        n_cols=n_cols,
        source="ocr",
        cells=cellules,
    )


def detecter_tableaux(page: PageContent) -> list[Table]:
    """Tableaux reconstruits à partir des lignes OCR de la page (les lignes natives sont ignorées)."""
    lignes = [x for x in page.lines if x.source == "ocr" and x.bbox is not None and x.text.strip()]
    if len(lignes) < MIN_ROWS * MIN_COLS:
        return []
    h = median(_hauteur(x) for x in lignes)
    tables: list[Table] = []
    for bloc in _blocs(_rangees(lignes), h):
        table = _table(bloc, h, page.page, len(tables) + 1)
        if table is not None:
            tables.append(table)
    return tables
