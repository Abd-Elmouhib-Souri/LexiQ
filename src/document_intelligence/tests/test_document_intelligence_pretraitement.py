"""Tests du prétraitement (images synthétiques, aucun modèle OCR)."""

from __future__ import annotations

from typing import Any

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from src.document_intelligence.reading.pretraitement import (  # noqa: E402
    estimer_inclinaison,
    pretraiter,
    redresser,
)


def _page_texte() -> Any:
    img = np.full((400, 600, 3), 255, np.uint8)
    for y in range(60, 360, 40):
        cv2.putText(img, "Salaire de base 641,013", (40, y), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
    return img


def _tourner(img: Any, angle: float) -> Any:
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(img, m, (w, h), borderValue=(255, 255, 255))


def test_page_droite_non_tournee() -> None:
    img = _page_texte()
    sortie, angle = redresser(img)
    assert angle == 0.0
    assert sortie.shape == img.shape


@pytest.mark.parametrize("angle", [4.0, -6.0])
def test_inclinaison_corrigee(angle: float) -> None:
    penchee = _tourner(_page_texte(), angle)
    redressee, corrige = redresser(penchee)
    assert abs(estimer_inclinaison(redressee)) < 1.0
    assert corrige != 0.0


def test_pretraiter_garde_la_taille() -> None:
    img = _page_texte()
    assert pretraiter(img).shape == img.shape
    assert pretraiter(img, binarisation=True).shape == img.shape


def _bord_noir(img: Any) -> Any:
    img = img.copy()
    img[:, :20] = 0
    img[-20:, :] = 0
    return img


def _taches(img: Any) -> Any:
    img = img.copy()
    cv2.circle(img, (12, 12), 8, (0, 0, 0), -1)
    cv2.circle(img, (img.shape[1] - 12, img.shape[0] - 12), 8, (0, 0, 0), -1)
    return img


@pytest.mark.parametrize("defaut", [_bord_noir, _taches])
def test_page_penchee_avec_defauts_de_scan_corrigee(defaut: Any) -> None:
    penchee = defaut(_tourner(_page_texte(), 5.0))
    assert abs(estimer_inclinaison(penchee) + 5.0) < 1.0  # angle de correction
    redressee, corrige = redresser(penchee)
    assert corrige != 0.0


def test_page_droite_avec_tampon_non_tournee() -> None:
    img = _page_texte()
    cv2.circle(img, (480, 300), 60, (40, 40, 160), 6)
    cv2.putText(img, "TAMPON", (430, 305), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (40, 40, 160), 2)
    _, angle = redresser(img)
    assert angle == 0.0
