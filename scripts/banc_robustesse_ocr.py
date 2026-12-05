"""Banc de robustesse de l'OCR (partie A) sur des scans FICTIFS.

Pour chaque image fictive et chaque dégradation (rotation, flou, bruit, faible contraste,
basse résolution, JPEG, éclairage inégal), on lit l'image avec l'OCR de production
(read_image), sans puis avec prétraitement, et on compte les valeurs attendues
retrouvées EN ENTIER dans une ligne OCR. Affiche des chiffres seulement.

Usage :
  python scripts/banc_robustesse_ocr.py attendus.json [--binarisation] [--out resultats.json]

attendus.json (documents FICTIFS uniquement ; chemins relatifs au fichier JSON) :
  {"fiche1.png": ["641,013", "Horaire :: 42"], "fiche2.jpg": [...]}
Exemple versionné : src/document_intelligence/evaluation/robustesse/attendus_scan_fictif.json
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

import cv2
import numpy as np

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from src.document_intelligence.reading.ocr import read_image  # noqa: E402
from src.document_intelligence.reading.pretraitement import pretraiter  # noqa: E402

GRAINE = 42


def _tourner(img: np.ndarray, angle: float) -> np.ndarray:
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(img, m, (w, h), borderValue=(255, 255, 255))


def _bruit(img: np.ndarray) -> np.ndarray:
    rng = np.random.default_rng(GRAINE)
    return np.clip(img.astype(np.float32) + rng.normal(0, 20, img.shape), 0, 255).astype(np.uint8)


def _contraste_faible(img: np.ndarray) -> np.ndarray:
    return cv2.convertScaleAbs(img, alpha=0.4, beta=120)


def _basse_resolution(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    petit = cv2.resize(img, (w // 2, h // 2), interpolation=cv2.INTER_AREA)
    return cv2.resize(petit, (w, h), interpolation=cv2.INTER_LINEAR)


def _jpeg(img: np.ndarray) -> np.ndarray:
    _, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 30])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def _eclairage(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    gradient = np.tile(np.linspace(1.0, 0.45, w, dtype=np.float32), (h, 1))[..., None]
    return np.clip(img.astype(np.float32) * gradient, 0, 255).astype(np.uint8)


DEGRADATIONS = {
    "original": lambda i: i,
    "rotation_3": lambda i: _tourner(i, 3),
    "rotation_7": lambda i: _tourner(i, 7),
    "flou": lambda i: cv2.GaussianBlur(i, (5, 5), 1.5),
    "bruit": _bruit,
    "contraste_faible": _contraste_faible,
    "basse_resolution": _basse_resolution,
    "jpeg_30": _jpeg,
    "eclairage_inegal": _eclairage,
}


def _norm(texte: str) -> str:
    texte = unicodedata.normalize("NFKC", texte)
    return "".join(texte.split()).lower()


def _lire(img: np.ndarray, dossier: Path, nom: str) -> tuple[list[str], list[float], float]:
    chemin = dossier / f"{nom}.png"
    cv2.imwrite(str(chemin), img)
    debut = time.perf_counter()
    doc = read_image(chemin)
    duree = time.perf_counter() - debut
    lignes = [ligne for page in doc.pages for ligne in page.lines]
    return [x.text for x in lignes], [float(x.confidence) for x in lignes], duree


def _trouvees(valeurs: list[str], lignes: list[str]) -> int:
    """Nombre de valeurs retrouvées en entier dans une ligne OCR.

    Une valeur peut s'écrire « libellé :: valeur » : le libellé ET la valeur doivent alors être
    dans la même ligne (évite qu'une valeur courte, comme « 42 », soit trouvée ailleurs).
    """
    lignes_n = [_norm(t) for t in lignes]
    total = 0
    for v in valeurs:
        morceaux = [_norm(m) for m in v.split("::")]
        if any(all(m in ligne for m in morceaux) for ligne in lignes_n):
            total += 1
    return total


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("attendus")
    p.add_argument("--binarisation", action="store_true")
    p.add_argument("--out")
    args = p.parse_args()

    chemin_attendus = Path(args.attendus).resolve()
    attendus: dict[str, list[str]] = json.loads(chemin_attendus.read_text(encoding="utf-8-sig"))
    resultats = []
    with tempfile.TemporaryDirectory() as tmp:
        dossier = Path(tmp)
        for k, (chemin, valeurs) in enumerate(attendus.items(), start=1):
            fichier = Path(chemin)
            if not fichier.is_absolute():
                fichier = chemin_attendus.parent / fichier
            image = cv2.imread(str(fichier), cv2.IMREAD_COLOR)
            if image is None:
                print(f"document {k} : illisible, ignoré")
                continue
            for nom, degrader in DEGRADATIONS.items():
                degradee = degrader(image)
                ligne = {"document": k, "degradation": nom, "attendues": len(valeurs)}
                for mode, img in (("sans", degradee),
                                  ("avec", pretraiter(degradee, args.binarisation))):
                    textes, confs, duree = _lire(img, dossier, f"{k}_{nom}_{mode}")
                    ligne[f"trouvees_{mode}"] = _trouvees(valeurs, textes)
                    ligne[f"confiance_{mode}"] = round(sum(confs) / len(confs), 3) if confs else 0.0
                    ligne[f"temps_{mode}_s"] = round(duree, 1)
                resultats.append(ligne)
                print(f"doc {k} | {nom:17s} | sans {ligne['trouvees_sans']}/{len(valeurs)} "
                      f"(conf {ligne['confiance_sans']}) | avec {ligne['trouvees_avec']}/{len(valeurs)} "
                      f"(conf {ligne['confiance_avec']})")

    for mode in ("sans", "avec"):
        total = sum(r[f"trouvees_{mode}"] for r in resultats)
        att = sum(r["attendues"] for r in resultats)
        print(f"TOTAL {mode} prétraitement : {total}/{att}")
    if args.out:
        Path(args.out).write_text(json.dumps(resultats, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
