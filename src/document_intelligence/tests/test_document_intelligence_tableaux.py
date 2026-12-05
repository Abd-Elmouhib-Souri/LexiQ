"""Tests de la reconstruction des tableaux scannés (lignes synthétiques, aucun modèle OCR)."""

from __future__ import annotations

from src.document_intelligence.intermediate import PageContent, TextLine
from src.document_intelligence.reading.tableaux import detecter_tableaux

H = 12.0


def _ligne(n: int, texte: str, x0: float, y0: float, largeur: float = 60.0,
           conf: float = 0.95, langue: str = "fr", source: str = "ocr") -> TextLine:
    return TextLine(line_id=f"p1_l{n}", page=1, text=texte, bbox=(x0, y0, x0 + largeur, y0 + H),
                    confidence=conf, source=source, language=langue)  # type: ignore[arg-type]


def _page(lignes: list[TextLine]) -> PageContent:
    return PageContent(page=1, width=595, height=842, kind="image", lines=lignes)


def _grille(textes: list[list[str | None]], langue: str = "fr") -> list[TextLine]:
    lignes, n = [], 0
    for i, rangee in enumerate(textes):
        for j, t in enumerate(rangee):
            if t is None:
                continue
            n += 1
            lignes.append(_ligne(n, t, 50 + 150 * j, 100 + 20 * i, langue=langue))
    return lignes


def test_tableau_3x3_reconstruit() -> None:
    tables = detecter_tableaux(_page(_grille([["Cat.", "Ech. 1", "Ech. 2"],
                                               ["1", "400,100", "410,200"],
                                               ["2", "420,300", "430,400"]])))
    assert len(tables) == 1
    t = tables[0]
    assert (t.n_rows, t.n_cols) == (3, 3)
    cases = {(c.row, c.col): c.text for c in t.cells}
    assert cases[(1, 1)] == "400,100"
    assert cases[(2, 2)] == "430,400"
    assert t.source == "ocr"


def test_case_vide_reste_none() -> None:
    tables = detecter_tableaux(_page(_grille([["A", "B", "C"],
                                               ["1", None, "3"],
                                               ["4", "5", "6"]])))
    case = next(c for c in tables[0].cells if (c.row, c.col) == (1, 1))
    assert case.text is None
    assert case.confidence == 0.0


def test_texte_courant_pas_un_tableau() -> None:
    lignes = [_ligne(i, "Article premier : texte courant sur toute la ligne", 50, 100 + 20 * i,
                     largeur=480) for i in range(5)]
    assert detecter_tableaux(_page(lignes)) == []


def test_confiance_minimum_et_bbox() -> None:
    lignes = _grille([["A", "B"], ["C", "D"]])
    lignes[3] = _ligne(4, "D", 200, 120, conf=0.61)
    t = detecter_tableaux(_page(lignes))[0]
    case = next(c for c in t.cells if (c.row, c.col) == (1, 1))
    assert case.confidence == 0.61
    assert case.bbox == (200, 120, 260, 132)


def test_tableau_arabe_colonne_zero_a_droite() -> None:
    t = detecter_tableaux(_page(_grille([["ج", "ب", "أ"], ["3", "2", "1"]], langue="ar")))[0]
    cases = {(c.row, c.col): c.text for c in t.cells}
    assert cases[(0, 0)] == "أ"  # colonne la plus à droite
    assert cases[(1, 2)] == "3"


def test_lignes_natives_ignorees() -> None:
    lignes = [_ligne(i, "x", 50 + 150 * (i % 2), 100 + 20 * (i // 2), source="natif")
              for i in range(6)]
    assert detecter_tableaux(_page(lignes)) == []


def test_entete_aligne_a_gauche_deux_colonnes() -> None:
    """Remarque de revue : valeurs alignées à gauche, de largeurs variables -> 3 x 2, pas 3 x 3."""
    lignes = [
        _ligne(1, "Salarie : Karim Ben Fictif", 50, 100, largeur=160),
        _ligne(2, "Periode : Mars 2026", 330, 100, largeur=120),
        _ligne(3, "Matricule : 0042", 50, 120, largeur=110),
        _ligne(4, "Date d'entree : 01/09/2019", 330, 120, largeur=170),
        _ligne(5, "Emploi : Agent administratif", 50, 140, largeur=180),
        _ligne(6, "Categorie : 3 - Echelon : 2", 330, 140, largeur=190),
    ]
    t = detecter_tableaux(_page(lignes))[0]
    assert (t.n_rows, t.n_cols) == (3, 2)
    assert all(c.text is not None for c in t.cells)
    cases = {(c.row, c.col): c.text for c in t.cells}
    assert cases[(0, 1)] == "Periode : Mars 2026"
    assert cases[(2, 1)] == "Categorie : 3 - Echelon : 2"


def test_libelle_et_montant_aligne_a_droite() -> None:
    lignes = []
    for i, (lib, mt, w) in enumerate([("Salaire de base", "641,013", 56), ("Prime", "36,000", 48),
                                      ("Salaire brut", "697,013", 56)]):
        lignes.append(_ligne(2 * i + 1, lib, 50, 100 + 20 * i, largeur=120))
        lignes.append(_ligne(2 * i + 2, mt, 400 - w, 100 + 20 * i, largeur=w))
    t = detecter_tableaux(_page(lignes))[0]
    assert (t.n_rows, t.n_cols) == (3, 2)
    assert {(c.row, c.col): c.text for c in t.cells}[(1, 1)] == "36,000"


def test_tableau_arabe_avec_montants_inconnu() -> None:
    """Remarque de revue : montants en langue « inconnu » -> le tableau reste arabe (col 0 à droite)."""
    lignes = []
    for i, (lib, mt) in enumerate([("الأجر الأساسي", "556,450"), ("منحة النقل", "56,000"),
                                   ("الأجر الخام", "612,450")]):
        lignes.append(_ligne(2 * i + 1, lib, 400, 100 + 20 * i, largeur=120, langue="ar"))
        lignes.append(_ligne(2 * i + 2, mt, 50, 100 + 20 * i, largeur=56, langue="inconnu"))
    t = detecter_tableaux(_page(lignes))[0]
    cases = {(c.row, c.col): c.text for c in t.cells}
    assert (t.n_rows, t.n_cols) == (3, 2)
    assert [cases[(i, 0)] for i in range(3)] == ["الأجر الأساسي", "منحة النقل", "الأجر الخام"]
    assert [cases[(i, 1)] for i in range(3)] == ["556,450", "56,000", "612,450"]
