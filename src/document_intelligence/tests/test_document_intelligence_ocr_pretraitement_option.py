"""Option DS3_OCR_PRETRAITEMENT (D120) : prétraitement branché dans ocr.py, désactivé par défaut.

Faux moteur OCR : aucun modèle n'est chargé. Seul le dernier test utilise OpenCV (vrai redressement).
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from src.document_intelligence.intermediate import IntermediateDocument, PageContent, PendingZone
from src.document_intelligence.reading import ocr
from src.document_intelligence.reading.ocr import OcrBox


class _Moteur:
    name = "faux"

    def __init__(self, boites: list[OcrBox]) -> None:
        self.boites = boites
        self.images: list[np.ndarray] = []

    def recognize(self, image, lang):  # noqa: ANN001, ANN201
        self.images.append(image)
        return list(self.boites)


def _doc() -> IntermediateDocument:
    zone = PendingZone(zone_id="p1_z1", page=1, bbox=(0.0, 0.0, 72.0, 72.0), reason="image")
    return IntermediateDocument(document_id="d", file_name="d.png", page_count=1, reader="test",
                                pages=[PageContent(page=1, width=72, height=72, kind="image", pending_zones=[zone])])


IMAGE = np.full((300, 300, 3), 255, dtype=np.uint8)
BOITE = OcrBox("Salaire de base 500,000", 0.97, (100.0, 140.0, 200.0, 160.0))


def _lire(monkeypatch: pytest.MonkeyPatch, moteur: _Moteur) -> IntermediateDocument:
    doc = _doc()
    ocr._ocr_pages(doc, lambda _z: (IMAGE, 300.0), moteur, "fr")
    return doc


def test_desactive_par_defaut_rien_n_est_pretraite(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ocr.PRETRAITEMENT_ENV, raising=False)

    def interdit(_image):  # noqa: ANN001, ANN202
        raise AssertionError("le prétraitement ne doit pas être appelé")

    monkeypatch.setattr(ocr, "pretraiter_image", interdit)
    moteur = _Moteur([BOITE])
    doc = _lire(monkeypatch, moteur)
    assert moteur.images[0] is IMAGE
    assert doc.pages[0].lines[0].bbox == (24.0, 33.6, 48.0, 38.4)
    assert not any(ocr.PRETRAITEMENT_ENV in w for w in doc.warnings)
    assert ocr.PRETRAITEMENT_SUFFIX not in ocr._reader_suffix()


def test_active_le_moteur_lit_l_image_pretraitee(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ocr.PRETRAITEMENT_ENV, "1")
    pretraitee = np.zeros_like(IMAGE)
    monkeypatch.setattr(ocr, "pretraiter_image", lambda _image: (pretraitee, 0.0))
    moteur = _Moteur([BOITE])
    doc = _lire(monkeypatch, moteur)
    assert moteur.images[0] is pretraitee
    assert doc.pages[0].lines[0].bbox == (24.0, 33.6, 48.0, 38.4)  # pas de rotation : position inchangée
    assert any("1 image(s) prétraitée(s)" in w and "dont 0 redressée(s)" in w for w in doc.warnings)
    assert ocr._reader_suffix().endswith("+" + ocr.PRETRAITEMENT_SUFFIX)


def test_active_positions_ramenees_dans_l_image_d_origine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ocr.PRETRAITEMENT_ENV, "1")
    monkeypatch.setattr(ocr, "pretraiter_image", lambda image: (image, 5.0))
    centre = OcrBox("Net à payer 538,000", 0.95, (140.0, 140.0, 160.0, 160.0))
    doc = _lire(monkeypatch, _Moteur([centre]))
    box = doc.pages[0].lines[0].bbox
    assert box is not None
    x0, y0, x1, y1 = box
    assert (x0 + x1) / 2 == pytest.approx(36.0, abs=0.1)  # le centre de l'image ne bouge pas par rotation
    assert (y0 + y1) / 2 == pytest.approx(36.0, abs=0.1)
    assert x1 - x0 > 20 * 72 / 300  # rectangle qui contient la boîte tournée : un peu plus grand
    assert any("dont 1 redressée(s)" in w for w in doc.warnings)


def test_echec_du_pretraitement_garde_l_image_d_origine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ocr.PRETRAITEMENT_ENV, "1")

    def casse(_image):  # noqa: ANN001, ANN202
        raise RuntimeError("opencv")

    monkeypatch.setattr(ocr, "pretraiter_image", casse)
    moteur = _Moteur([BOITE])
    doc = _lire(monkeypatch, moteur)
    assert moteur.images[0] is IMAGE
    assert len(doc.pages[0].lines) == 1
    assert any("échec du prétraitement des zones ['p1_z1 (RuntimeError)']" in w for w in doc.warnings)


def test_unrotate_bbox_inverse_la_rotation() -> None:
    w, h, angle = 400, 300, 7.0
    t = math.radians(angle)
    a, b = math.cos(t), math.sin(t)
    cx, cy = w / 2, h / 2

    def tourner(x: float, y: float) -> tuple[float, float]:  # même formule que cv2.getRotationMatrix2D
        return a * x + b * y + (1 - a) * cx - b * cy, -b * x + a * y + b * cx + (1 - a) * cy

    x, y = tourner(120.0, 80.0)
    x0, y0, x1, y1 = ocr.unrotate_bbox((x, y, x, y), angle, w, h)
    assert (x0, y0) == pytest.approx((120.0, 80.0), abs=1e-6)
    assert (x1, y1) == pytest.approx((120.0, 80.0), abs=1e-6)
    assert ocr.unrotate_bbox((1.0, 2.0, 3.0, 4.0), 0.0, w, h) == (1.0, 2.0, 3.0, 4.0)


def test_pretraiter_image_redresse_une_page_inclinee() -> None:
    cv2 = pytest.importorskip("cv2")
    page = np.full((600, 600, 3), 255, dtype=np.uint8)
    for k in range(12):
        cv2.rectangle(page, (80, 80 + 40 * k), (520, 92 + 40 * k), (0, 0, 0), -1)
    m = cv2.getRotationMatrix2D((300, 300), 4.0, 1.0)
    inclinee = cv2.warpAffine(page, m, (600, 600), borderValue=(255, 255, 255))
    image, angle = ocr.pretraiter_image(inclinee)
    assert image.shape == inclinee.shape
    assert angle == pytest.approx(-4.0, abs=0.5)


@pytest.mark.parametrize("valeur", [None, "0", "", "oui"])
def test_option_eteinte_sortie_identique(monkeypatch: pytest.MonkeyPatch, valeur: str | None) -> None:
    """Demande de revue : option éteinte (absente, 0, vide, autre valeur) -> sortie identique au comportement d'origine."""
    monkeypatch.delenv(ocr.PRETRAITEMENT_ENV, raising=False)
    avant = _lire(monkeypatch, _Moteur([BOITE]))

    def interdit(_image):  # noqa: ANN001, ANN202
        raise AssertionError("le prétraitement ne doit pas être appelé")

    monkeypatch.setattr(ocr, "pretraiter_image", interdit)
    if valeur is not None:
        monkeypatch.setenv(ocr.PRETRAITEMENT_ENV, valeur)
    apres = _lire(monkeypatch, _Moteur([BOITE]))
    assert apres.model_dump() == avant.model_dump()
    assert ocr._reader_suffix() == ocr.READER_SUFFIX


def test_version_du_cache_suit_l_option(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.document_intelligence.reading import ocr_cache

    assert ocr_cache.PRETRAITEMENT_ENV == ocr.PRETRAITEMENT_ENV
    assert ocr_cache.PRETRAITEMENT_VERSION == "+" + ocr.PRETRAITEMENT_SUFFIX
    for nom in (ocr.PRETRAITEMENT_ENV, ocr.CHIFFRES_FT_ENV, ocr.COLONNES_ENV):
        monkeypatch.delenv(nom, raising=False)
    eteinte = ocr_cache.current_version()
    assert eteinte == ocr_cache.CACHE_VERSION
    monkeypatch.setenv(ocr.PRETRAITEMENT_ENV, "1")
    assert ocr_cache.current_version() == eteinte + "+pretraitement"
    assert ocr_cache.version_code() != ocr_cache.version_code(eteinte)


@pytest.mark.parametrize("angle", [3.0, 5.0, 7.0])
def test_lignes_proches_chaque_montant_reste_avec_son_libelle(monkeypatch: pytest.MonkeyPatch, angle: float) -> None:
    """Remarque de revue (P1) : les lignes sont regroupées sur l'image redressée, puis ramenées.

    Ramener chaque boîte avant le regroupement agrandit les boîtes (rectangle qui contient la boîte tournée) : deux
    lignes espacées de 30 px se chevauchaient et un montant passait à la ligne voisine."""
    monkeypatch.setenv(ocr.PRETRAITEMENT_ENV, "1")
    grande = np.full((2000, 2000, 3), 255, dtype=np.uint8)
    monkeypatch.setattr(ocr, "pretraiter_image", lambda image: (image, angle))
    boites = [
        OcrBox("Salaire de base", 0.97, (100.0, 100.0, 300.0, 130.0)),
        OcrBox("640,000", 0.95, (1000.0, 100.0, 1150.0, 130.0)),
        OcrBox("Prime de transport", 0.96, (100.0, 160.0, 330.0, 190.0)),
        OcrBox("56,000", 0.94, (1000.0, 160.0, 1150.0, 190.0)),
    ]
    doc = _doc()
    ocr._ocr_pages(doc, lambda _z: (grande, 300.0), _Moteur(boites), "fr")
    textes = [line.text for line in doc.pages[0].lines]
    assert textes == ["Salaire de base  640,000", "Prime de transport  56,000"]
