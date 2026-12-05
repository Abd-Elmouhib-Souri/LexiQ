"""Prétraitement d'image pour l'OCR (partie A) : redressement, débruitage, contraste, binarisation.

Module autonome : il n'est pas appelé par la production (aucun changement de comportement).
Il sert au banc de robustesse (scripts/banc_robustesse_ocr.py).
"""

from __future__ import annotations

import cv2
import numpy as np

ANGLE_MAX = 15.0  # au-delà, on ne redresse pas (estimation peu fiable)


def _gris(image: np.ndarray) -> np.ndarray:
    if image.ndim == 3:
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return image


def estimer_inclinaison(image: np.ndarray, pas: float = 0.2) -> float:
    """Angle (en degrés) dont il faut tourner l'image pour remettre le texte à l'horizontale.

    Méthode du profil de projection : on tourne une version binaire réduite de l'image
    de -ANGLE_MAX à +ANGLE_MAX et on garde l'angle qui maximise la variance des sommes
    par ligne (les lignes de texte deviennent alors des pics nets). Les bords noirs de
    scanner, les taches et les tampons pèsent très peu dans cette mesure.
    """
    gris = _gris(image)
    h, w = gris.shape[:2]
    echelle = min(1.0, 800.0 / max(h, w))
    if echelle < 1.0:
        gris = cv2.resize(gris, (int(w * echelle), int(h * echelle)), interpolation=cv2.INTER_AREA)
    _, binaire = cv2.threshold(gris, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # retire les grandes taches pleines (bords de scanner) : on ne garde que les traits fins
    noyau = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15))
    pleins = cv2.morphologyEx(binaire, cv2.MORPH_OPEN, noyau)
    binaire = cv2.subtract(binaire, pleins)
    if cv2.countNonZero(binaire) < 50:
        return 0.0
    hb, wb = binaire.shape[:2]
    centre = (wb / 2, hb / 2)

    def score(angle: float) -> float:
        m = cv2.getRotationMatrix2D(centre, angle, 1.0)
        tournee = cv2.warpAffine(binaire, m, (int(wb), int(hb)), flags=cv2.INTER_NEAREST, borderValue=(0.0,))
        return float(np.var(tournee.sum(axis=1, dtype=np.float64)))

    angles = [float(a) for a in np.arange(-ANGLE_MAX, ANGLE_MAX + 1e-9, 1.0)]
    meilleur = max(angles, key=score)
    fins = [float(a) for a in np.arange(meilleur - 1.0, meilleur + 1.0 + 1e-9, pas)]
    return float(max(fins, key=score))


def redresser(image: np.ndarray) -> tuple[np.ndarray, float]:
    """Tourne l'image pour remettre le texte à l'horizontale ; renvoie (image, angle corrigé)."""
    angle = estimer_inclinaison(image)
    if abs(angle) < 0.3 or abs(angle) >= ANGLE_MAX:
        return image, 0.0
    h, w = image.shape[:2]
    matrice = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    blanc: tuple[float, ...] = (255.0, 255.0, 255.0) if image.ndim == 3 else (255.0,)
    tournee = cv2.warpAffine(image, matrice, (w, h), flags=cv2.INTER_CUBIC,
                             borderMode=cv2.BORDER_CONSTANT, borderValue=blanc)
    return tournee, angle


def debruiter(image: np.ndarray) -> np.ndarray:
    if image.ndim == 3:
        return cv2.fastNlMeansDenoisingColored(image, None, 7, 7, 7, 21)
    return cv2.fastNlMeansDenoising(image, None, 7, 7, 21)


def contraste(image: np.ndarray) -> np.ndarray:
    """CLAHE sur la luminance : corrige le faible contraste et l'éclairage inégal."""
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    if image.ndim == 3:
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        lab[:, :, 0] = clahe.apply(lab[:, :, 0])
        return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    return clahe.apply(image)


def binariser(image: np.ndarray) -> np.ndarray:
    gris = _gris(image)
    binaire = cv2.adaptiveThreshold(gris, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                    cv2.THRESH_BINARY, 31, 15)
    return cv2.cvtColor(binaire, cv2.COLOR_GRAY2BGR)


def pretraiter(image: np.ndarray, binarisation: bool = False) -> np.ndarray:
    """Chaîne complète : redressement → débruitage → contraste (→ binarisation en option)."""
    image, _ = redresser(image)
    image = debruiter(image)
    image = contraste(image)
    if binarisation:
        image = binariser(image)
    return image
