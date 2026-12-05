"""Option DS3_OCR_TABLEAUX (D119) : reconstruction des tableaux branchée dans ocr.py, désactivée par défaut.

Faux moteur OCR : aucun modèle n'est chargé.
"""

from __future__ import annotations

import numpy as np
import pytest

from src.document_intelligence.intermediate import IntermediateDocument, PageContent, PendingZone
from src.document_intelligence.reading import ocr
from src.document_intelligence.reading.ocr import OcrBox


class _Moteur:
    name = "faux"

    def __init__(self, boites: list[OcrBox]) -> None:
        self.boites = boites

    def recognize(self, image, lang):  # noqa: ANN001, ANN201
        return list(self.boites)


IMAGE = np.full((1000, 1000, 3), 255, dtype=np.uint8)
# grille 3 x 2 : libellé à gauche, montant à droite (pixels à 300 DPI)
GRILLE = [
    OcrBox("Salaire de base", 0.97, (100.0, 100.0, 400.0, 130.0)),
    OcrBox("641,013", 0.95, (700.0, 100.0, 850.0, 130.0)),
    OcrBox("Prime", 0.96, (100.0, 160.0, 220.0, 190.0)),
    OcrBox("36,000", 0.94, (700.0, 160.0, 830.0, 190.0)),
    OcrBox("Salaire brut", 0.98, (100.0, 220.0, 360.0, 250.0)),
    OcrBox("697,013", 0.93, (700.0, 220.0, 850.0, 250.0)),
]


def _lire(boites: list[OcrBox]) -> IntermediateDocument:
    zone = PendingZone(zone_id="p1_z1", page=1, bbox=(0.0, 0.0, 240.0, 240.0), reason="image")
    doc = IntermediateDocument(document_id="d", file_name="d.png", page_count=1, reader="test",
                               pages=[PageContent(page=1, width=240, height=240, kind="image", pending_zones=[zone])])
    ocr._ocr_pages(doc, lambda _z: (IMAGE, 300.0), _Moteur(boites), "fr")
    return doc


@pytest.mark.parametrize("valeur", [None, "0", "", "oui"])
def test_option_eteinte_sortie_identique(monkeypatch: pytest.MonkeyPatch, valeur: str | None) -> None:
    for nom in (ocr.TABLEAUX_ENV, ocr.COLONNES_ENV, ocr.PRETRAITEMENT_ENV, ocr.CHIFFRES_FT_ENV):
        monkeypatch.delenv(nom, raising=False)
    avant = _lire(GRILLE)
    if valeur is not None:
        monkeypatch.setenv(ocr.TABLEAUX_ENV, valeur)
    apres = _lire(GRILLE)
    assert apres.model_dump() == avant.model_dump()
    assert apres.pages[0].tables == []
    assert ocr._reader_suffix() == ocr.READER_SUFFIX


def test_option_active_remplit_page_tables_sans_changer_les_lignes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ocr.TABLEAUX_ENV, raising=False)
    sans = _lire(GRILLE)
    monkeypatch.setenv(ocr.TABLEAUX_ENV, "1")
    avec = _lire(GRILLE)
    assert avec.pages[0].lines == sans.pages[0].lines  # lignes inchangées
    [table] = avec.pages[0].tables
    assert (table.table_id, table.source, table.n_rows, table.n_cols) == ("p1_t1", "ocr", 3, 2)
    cases = {(c.row, c.col): c.text for c in table.cells}
    assert cases[(0, 1)] == "641,013" and cases[(2, 0)] == "Salaire brut"
    assert any("1 tableau(x) reconstruit(s)" in w for w in avec.warnings)
    assert ocr._reader_suffix().endswith("+" + ocr.TABLEAUX_SUFFIX)


def test_option_active_page_sans_tableau(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ocr.TABLEAUX_ENV, "1")
    doc = _lire([OcrBox("Une seule ligne de texte courant", 0.9, (100.0, 100.0, 800.0, 130.0))])
    assert doc.pages[0].tables == []
    assert any("0 tableau(x) reconstruit(s)" in w for w in doc.warnings)


def test_echec_de_la_reconstruction_garde_les_lignes(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.document_intelligence.reading import tableaux

    monkeypatch.setenv(ocr.TABLEAUX_ENV, "1")

    def casse(_page):  # noqa: ANN001, ANN202
        raise RuntimeError("tableaux")

    monkeypatch.setattr(tableaux, "detecter_tableaux", casse)
    doc = _lire(GRILLE)
    assert len(doc.pages[0].lines) == 3 and doc.pages[0].tables == []
    assert any("échec de la reconstruction des tableaux (['p1_z1 (RuntimeError)'])" in w for w in doc.warnings)


def test_version_du_cache_suit_l_option(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.document_intelligence.reading import ocr_cache

    assert ocr_cache.TABLEAUX_ENV == ocr.TABLEAUX_ENV
    assert ocr_cache.TABLEAUX_VERSION == "+" + ocr.TABLEAUX_SUFFIX
    for nom in (ocr.TABLEAUX_ENV, ocr.COLONNES_ENV, ocr.PRETRAITEMENT_ENV, ocr.CHIFFRES_FT_ENV):
        monkeypatch.delenv(nom, raising=False)
    eteinte = ocr_cache.current_version()
    monkeypatch.setenv(ocr.TABLEAUX_ENV, "1")
    assert ocr_cache.current_version() == eteinte + "+tableaux"
    assert ocr_cache.version_code() != ocr_cache.version_code(eteinte)


def test_grille_montants_proches_une_case_par_montant(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cas g03 : montants voisins séparés d'environ 1,9 hauteur de ligne (moins que les 3 hauteurs de D118), et une case
    vide. Chaque montant doit avoir sa case ; les mots d'un libellé (blanc d'environ 0,3 hauteur) restent ensemble."""
    monkeypatch.setenv(ocr.TABLEAUX_ENV, "1")
    monkeypatch.delenv(ocr.COLONNES_ENV, raising=False)
    h, pas, x_mt = 55.0, 258.0, 780.0
    boites = [OcrBox("Échelon", 0.99, (150.0, 470.0, 310.0, 470.0 + h))]
    boites += [OcrBox(str(j + 1), 0.99, (x_mt + 60 + pas * j, 470.0, x_mt + 90 + pas * j, 470.0 + h)) for j in range(5)]
    valeurs: dict[int, list[str | None]] = {1: ["455,000", "464,100", "473,200", "482,300", "491,400"],
                                           2: ["495,000", "504,900", None, "524,700", "534,600"]}
    for i, ligne in valeurs.items():
        y = 470.0 + 95 * i
        boites.append(OcrBox("Catégorie", 0.98, (150.0, y, 330.0, y + h)))
        boites.append(OcrBox(str(i), 0.98, (347.0, y, 370.0, y + h)))  # blanc de 0,3 hauteur : même case
        boites += [OcrBox(v, 0.97, (x_mt + pas * j, y, x_mt + 150 + pas * j, y + h))
                   for j, v in enumerate(ligne) if v is not None]
    page = np.full((1200, 2400, 3), 255, dtype=np.uint8)
    zone = PendingZone(zone_id="p1_z1", page=1, bbox=(0.0, 0.0, 576.0, 288.0), reason="image")
    doc = IntermediateDocument(document_id="g", file_name="g.png", page_count=1, reader="test",
                               pages=[PageContent(page=1, width=576, height=288, kind="image", pending_zones=[zone])])
    ocr._ocr_pages(doc, lambda _z: (page, 300.0), _Moteur(boites), "fr")
    [table] = doc.pages[0].tables
    assert (table.n_rows, table.n_cols) == (3, 6)
    cases = {(c.row, c.col): c.text for c in table.cells}
    assert cases[(1, 0)] == "Catégorie  1" and cases[(2, 0)] == "Catégorie  2"
    assert [cases[(1, j)] for j in range(1, 6)] == valeurs[1]
    assert [cases[(2, j)] for j in range(1, 6)] == valeurs[2]  # case vide à None
    assert [cases[(0, j)] for j in range(1, 6)] == ["1", "2", "3", "4", "5"]


@pytest.mark.parametrize("angle", [5.0, 7.0, 10.0])
def test_pretraitement_et_tableaux_page_penchee(monkeypatch: pytest.MonkeyPatch, angle: float) -> None:
    """Remarque de revue (P1) : avec DS3_OCR_PRETRAITEMENT=1 et DS3_OCR_TABLEAUX=1 sur une page penchée, les cases sont
    construites sur l'image redressée, puis ramenées. Chaque montant reste dans sa case, rangée par rangée."""
    monkeypatch.setenv(ocr.TABLEAUX_ENV, "1")
    monkeypatch.setenv(ocr.PRETRAITEMENT_ENV, "1")
    monkeypatch.setattr(ocr, "pretraiter_image", lambda image: (image, angle))
    lignes = [("Salaire de base", "641,013"), ("Prime de transport", "56,000"), ("Prime de rendement", "36,000"),
              ("Salaire brut", "733,013")]
    boites = []
    for i, (libelle, montant) in enumerate(lignes):
        y = 300.0 + 55 * i  # rangées espacées de 55 px (hauteur 30 px)
        boites.append(OcrBox(libelle, 0.97, (200.0, y, 520.0, y + 30)))
        boites.append(OcrBox(montant, 0.95, (1400.0, y, 1550.0, y + 30)))
    page = np.full((2000, 2000, 3), 255, dtype=np.uint8)
    zone = PendingZone(zone_id="p1_z1", page=1, bbox=(0.0, 0.0, 480.0, 480.0), reason="image")
    doc = IntermediateDocument(document_id="d", file_name="d.png", page_count=1, reader="test",
                               pages=[PageContent(page=1, width=480, height=480, kind="image", pending_zones=[zone])])
    ocr._ocr_pages(doc, lambda _z: (page, 300.0), _Moteur(boites), "fr")
    [table] = doc.pages[0].tables
    assert (table.n_rows, table.n_cols) == (4, 2)
    cases = {(c.row, c.col): c.text for c in table.cells}
    assert [(cases[(i, 0)], cases[(i, 1)]) for i in range(4)] == lignes
    x0, y0, x1, y1 = table.bbox  # bbox ramenée dans l'image d'origine, en points PDF, dans la page
    assert 0 <= x0 < x1 <= 480 and 0 <= y0 < y1 <= 480
