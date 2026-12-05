"""OCR (partie A) : lit les zones laissées en attente par le lecteur natif, avec PaddleOCR (PP-OCRv5).

Entrées :
- `ocr_pending_zones(doc, pdf_path)` : un `IntermediateDocument` produit par `pdf_natif.read_pdf` ;
  chaque `PendingZone` (image, scan, texte natif illisible) est rendue en image puis lue ;
- `read_image(path)` : une image PNG/JPG, lue en entier comme une page.

Règles :
- « citation ou silence » : on ne devine jamais un texte. Une zone où l'OCR ne lit rien reste dans
  `pending_zones`, avec un avertissement ; aucune ligne n'est inventée ;
- aucune confiance n'est filtrée par seuil (le consommateur décide, voir D39) : chaque ligne porte la
  vraie confiance de l'OCR (le minimum de ses morceaux quand plusieurs boîtes forment une ligne) ;
- bbox en points PDF : `zone.x0 + px * 72 / dpi`, `zone.y0 + py * 72 / dpi` ;
- les identifiants `p{page}_l{n}` continuent la numérotation de la page, sans doublon ;
- ordre de lecture : une ligne surtout arabe est lue de droite à gauche (PP-OCRv5 rend chaque mot
  arabe en ordre logique, mais le détecteur découpe la ligne en mots : on les remet dans le bon ordre).

Relecture expérimentale des chiffres (désactivée par défaut, voir `CHIFFRES_FT_ENV`) : le modèle arabe
pré-entraîné perd les chiffres pris dans une ligne arabe. Avec `DS3_OCR_CHIFFRES_FT=1`, chaque boîte d'une zone
arabe est relue par le modèle fine-tuné exporté (dossier `DS3_OCR_AR_REC_DIR`) ; la lecture fine-tunée n'est
gardée que si elle contient des chiffres absents de la lecture de production (voir `pick_digits`).

Colonnes expérimentales (désactivées par défaut, voir `COLONNES_ENV`) : avec `DS3_OCR_COLONNES=1`, une rangée
coupée par un grand blanc horizontal (deux colonnes de texte, cellules d'un tableau) donne une ligne par colonne
au lieu d'une seule ligne qui mélange les deux (voir `split_columns`), et un bloc de telles rangées est lu colonne
par colonne (voir `column_order`).

Prétraitement expérimental (désactivé par défaut, voir `PRETRAITEMENT_ENV`, D117) : avec `DS3_OCR_PRETRAITEMENT=1`,
chaque image est redressée, débruitée et contrastée avant l'OCR (`reading/pretraitement.py`, D117). Les positions lues
sur l'image redressée sont regroupées en lignes sur cette image (où les lignes sont horizontales), puis la bbox de
chaque ligne est ramenée dans l'image d'origine (voir `unrotate_bbox`) : les citations restent justes.

Tableaux expérimentaux (désactivés par défaut, voir `TABLEAUX_ENV`, D119) : avec `DS3_OCR_TABLEAUX=1`, les tableaux
de chaque page lue par l'OCR sont reconstruits case par case (`reading/tableaux.py`) et ajoutés à `page.tables`. La
reconstruction part des rangées coupées en cases (comme `DS3_OCR_COLONNES=1`, voir `split_columns`, mais avec un blanc
plus petit, `TABLE_GAP_LINE_HEIGHTS`), et les lignes de la page ne changent pas : elles suivent toujours
`DS3_OCR_COLONNES`.

Usage (depuis la racine du dépôt) :
    python -m src.document_intelligence.reading.ocr document.pdf [--json sortie.json]
    python -m src.document_intelligence.reading.ocr scan.png
"""

from __future__ import annotations

import argparse
import collections
import functools
import math
import os
import re
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal, Protocol

import numpy as np
import pymupdf
from numpy.typing import NDArray
from PIL import Image

from src.document_intelligence.intermediate import (
    BBox,
    IntermediateDocument,
    PageContent,
    PendingZone,
    Table,
    TextLine,
    detect_language,
)
from src.document_intelligence.reading.inventory import DEFAULT_DPI
from src.document_intelligence.reading.pdf_natif import (
    ROW_SEPARATOR,
    SAME_ROW_OVERLAP,
    read_pdf,
)

READER_SUFFIX: Final = "ocr_paddle-0.1"
IMAGE_READER_NAME: Final = "ocr_image-0.1"

OCR_DPI: Final = DEFAULT_DPI
"""Résolution constante de rendu des zones PDF (300 DPI, comme l'export de l'inventaire)."""

CONTAINED_RATIO: Final = 0.8
"""Une boîte dont au moins 80 % de la surface est dans une boîte plus grande est un doublon de détection
(ex. la hamza « ء » détectée à part au-dessus d'un mot déjà lu) : elle est ignorée."""

IMAGE_EXTENSIONS: Final = frozenset({".png", ".jpg", ".jpeg"})

OcrLang = Literal["ar", "fr"]
LangOption = Literal["ar", "fr", "auto"]
Image3 = NDArray[np.uint8]
"""Image H x W x 3, canaux BGR (convention OpenCV attendue par PaddleOCR)."""

_LINE_ID: Final = re.compile(r"^p(\d+)_l(\d+)$")

REC_MODELS: Final[dict[OcrLang, str]] = {
    "ar": "arabic_PP-OCRv5_mobile_rec",  # arabe + lettres latines + chiffres
    "fr": "latin_PP-OCRv5_mobile_rec",  # alphabet latin avec accents
}
"""Modèles de reconnaissance nommés explicitement : quand le détecteur est nommé, PaddleOCR ignore
`lang` et prendrait son modèle par défaut (PP-OCRv6, pas arabe)."""

DET_MODEL: Final = "PP-OCRv5_mobile_det"
"""Détecteur de texte (voir `PaddleEngine` : le modèle server plante sur les pages A4 entières)."""

DET_LIMIT_SIDE_LEN: Final = 1600
"""D116 : côté le plus long de l'image donnée au détecteur (l'image est réduite seulement si elle est plus grande).
La reconnaissance lit toujours les zones dans l'image en pleine résolution. Mesure (`profil_ocr.py`, scans fictifs) :
chaque lecture 2 fois plus rapide, autant ou plus de valeurs retrouvées qu'avec l'image entière."""

DET_LIMIT_TYPE: Final = "max"


@dataclass(frozen=True)
class OcrBox:
    """Un morceau de texte lu par l'OCR, bbox en pixels de l'image lue."""

    text: str
    score: float
    bbox: BBox


class OcrEngine(Protocol):
    """Moteur d'OCR : détecte et reconnaît le texte d'une image."""

    name: str

    def recognize(self, image: Image3, lang: OcrLang) -> list[OcrBox]: ...


class PaddleEngine:
    """PaddleOCR 3.x (détection PP-OCRv5 + reconnaissance PP-OCRv5 arabe ou latine), sur CPU.

    - un pipeline par langue, créé à la première utilisation puis gardé ;
    - oneDNN désactivé : Paddle 3.3 sous Windows plante avec oneDNN sur PP-OCRv5
      (« ConvertPirAttribute2RuntimeAttribute not support ») ;
    - pas de redressement de document ni de classification d'orientation : les zones viennent de
      PDF déjà droits ; ça évite aussi deux modèles de plus ;
    - détecteur `PP-OCRv5_mobile_det` : `PP-OCRv5_server_det` plante (access violation native, sans
      exception Python) sur une page A4 entière à 300 DPI (2480 x 3508 px). Le mobile lit la même page fictive
      en ~35 s, avec les mêmes nombres retrouvés que le server limité à 2000 px (lui ~4 min par page).
    - image donnée au détecteur limitée à 1600 px de côté (D116) : la page A4 à 300 DPI est réduite pour la seule
      détection, la reconnaissance garde la pleine résolution.
    """

    name = "paddleocr-ppocrv5"

    def __init__(self, det_model: str = DET_MODEL, det_limit_side_len: int | None = DET_LIMIT_SIDE_LEN,
                 det_limit_type: str = DET_LIMIT_TYPE) -> None:
        self.det_model = det_model
        # Taille de l'image donnée au détecteur (D116). None = réglage de PaddleOCR, image entière (D103) :
        # gardé pour la mesure (profil_ocr.py, evaluer_cer_reel.py --detecteur-image-entiere).
        self.det_limit_side_len = det_limit_side_len
        self.det_limit_type = det_limit_type
        self._pipelines: dict[OcrLang, Any] = {}

    def _pipeline(self, lang: OcrLang) -> Any:
        if lang not in self._pipelines:
            os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
            from paddleocr import PaddleOCR  # type: ignore[import-untyped]

            limits: dict[str, Any] = {}
            if self.det_limit_side_len is not None:
                limits["text_det_limit_side_len"] = self.det_limit_side_len
                limits["text_det_limit_type"] = self.det_limit_type
            self._pipelines[lang] = PaddleOCR(
                text_detection_model_name=self.det_model,
                text_recognition_model_name=REC_MODELS[lang],
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
                device="cpu",
                enable_mkldnn=False,
                **limits,
            )
        return self._pipelines[lang]

    def recognize(self, image: Image3, lang: OcrLang) -> list[OcrBox]:
        boxes: list[OcrBox] = []
        for result in self._pipeline(lang).predict(image):
            for text, score, box in zip(result["rec_texts"], result["rec_scores"], result["rec_boxes"], strict=True):
                x0, y0, x1, y1 = (float(v) for v in box)
                boxes.append(OcrBox(text=str(text), score=float(score), bbox=(x0, y0, x1, y1)))
        return boxes


@functools.cache
def default_engine() -> PaddleEngine:
    """Moteur partagé par défaut (les modèles ne sont chargés qu'une fois par processus)."""
    return PaddleEngine()


# ---------------------------------------------------------------- relecture des chiffres (expérimental)

CHIFFRES_FT_ENV: Final = "DS3_OCR_CHIFFRES_FT"
"""Interrupteur : `1` active la relecture des boîtes arabes par le modèle fine-tuné. Absent ou autre valeur :
comportement d'origine, rien n'est relu ni chargé."""
AR_REC_DIR_ENV: Final = "DS3_OCR_AR_REC_DIR"
"""Dossier (hors dépôt) du modèle fine-tuné exporté au format d'inférence PaddleX (config
`arabic_PP-OCRv5_mobile_rec`) : `inference.json`, `inference.pdiparams`, `inference.yml`."""
CHIFFRES_FT_SUFFIX: Final = "chiffres_ft"
"""Ajouté au nom du lecteur (`doc.reader`) quand l'interrupteur est actif."""


def chiffres_ft_enabled() -> bool:
    return os.environ.get(CHIFFRES_FT_ENV, "").strip() == "1"


class CropReader(Protocol):
    """Reconnaissance seule : un texte et sa confiance par morceau d'image (BGR)."""

    def read_crops(self, crops: Sequence[Image3]) -> list[tuple[str, float]]: ...


class PaddleCropReader:
    """Modèle de reconnaissance fine-tuné exporté (PaddleX `TextRecognition`), sur CPU, oneDNN désactivé.

    Un morceau par appel (lots de taille 1) : la lecture d'un morceau ne dépend pas des autres morceaux du lot.
    """

    def __init__(self, model_dir: Path) -> None:
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        from paddleocr import TextRecognition  # type: ignore[import-untyped]

        self._rec = TextRecognition(model_name=REC_MODELS["ar"], model_dir=str(model_dir), device="cpu",
                                    enable_mkldnn=False)

    def read_crops(self, crops: Sequence[Image3]) -> list[tuple[str, float]]:
        if not crops:
            return []
        return [(str(r["rec_text"]), float(r["rec_score"])) for r in self._rec.predict(list(crops), batch_size=1)]


@functools.cache
def _paddle_crop_reader(model_dir: str) -> PaddleCropReader:
    return PaddleCropReader(Path(model_dir))


def default_crop_reader() -> CropReader:
    """Lecteur fine-tuné du dossier `DS3_OCR_AR_REC_DIR` ; `ValueError` si le dossier n'est pas utilisable."""
    raw = os.environ.get(AR_REC_DIR_ENV, "").strip()
    if not raw or not (Path(raw) / "inference.pdiparams").is_file():
        raise ValueError(f"{AR_REC_DIR_ENV} ne désigne pas un modèle d'inférence exporté")
    return _paddle_crop_reader(str(Path(raw).resolve()))


def _digits(text: str) -> collections.Counter[str]:
    return collections.Counter(c for c in text if c.isdigit())


def pick_digits(production: OcrBox, finetuned: tuple[str, float]) -> OcrBox:
    """Garde la lecture fine-tunée si elle contient des chiffres absents de la production (en nombre), sinon la
    production. La boîte garde sa position ; sa confiance est celle de la lecture retenue (aucun seuil)."""
    text, score = finetuned[0].strip(), finetuned[1]
    if text and _digits(text) - _digits(production.text):
        return OcrBox(text, score, production.bbox)
    return production


def crop_box(image: Image3, bbox: BBox) -> Image3 | None:
    """Morceau de l'image sous la boîte (pixels), ou `None` si la boîte est vide ou hors de l'image."""
    height, width = image.shape[:2]
    left, top = max(0, math.floor(bbox[0])), max(0, math.floor(bbox[1]))
    right, bottom = min(width, math.ceil(bbox[2])), min(height, math.ceil(bbox[3]))
    if right <= left or bottom <= top:
        return None
    return np.ascontiguousarray(image[top:bottom, left:right])


def reread_digits(reader: CropReader, image: Image3, boxes: Sequence[OcrBox]) -> tuple[list[OcrBox], int]:
    """Relit chaque boîte avec le modèle fine-tuné ; renvoie les boîtes retenues et le nombre de lectures
    fine-tunées gardées."""
    usable = [(i, crop) for i, b in enumerate(boxes) if (crop := crop_box(image, b.bbox)) is not None]
    reads = dict(zip((i for i, _ in usable), reader.read_crops([crop for _, crop in usable]), strict=True))
    out = [pick_digits(b, reads[i]) if i in reads else b for i, b in enumerate(boxes)]
    return out, sum(new is not old for new, old in zip(out, boxes, strict=True))


# ---------------------------------------------------------------- prétraitement (expérimental)

PRETRAITEMENT_ENV: Final = "DS3_OCR_PRETRAITEMENT"
"""Interrupteur (D117) : `1` redresse, débruite et contraste chaque image avant l'OCR (D117). Absent ou autre valeur :
comportement d'origine, rien n'est importé ni modifié."""
PRETRAITEMENT_SUFFIX: Final = "pretraitement"
"""Ajouté au nom du lecteur (`doc.reader`) quand l'interrupteur est actif."""


def pretraitement_enabled() -> bool:
    return os.environ.get(PRETRAITEMENT_ENV, "").strip() == "1"


def pretraiter_image(image: Image3) -> tuple[Image3, float]:
    """Redressement, débruitage, contraste (D117) ; renvoie l'image et l'angle de redressement (degrés, 0 si aucun).

    Import tardif : OpenCV n'est chargé que si l'interrupteur est actif."""
    from src.document_intelligence.reading.pretraitement import contraste, debruiter, redresser

    redressee, angle = redresser(image)
    return np.ascontiguousarray(contraste(debruiter(redressee))), float(angle)


def unrotate_bbox(bbox: BBox, angle: float, width: int, height: int) -> BBox:
    """Ramène une boîte lue sur l'image redressée dans l'image d'origine.

    Le redressement tourne l'image de `angle` degrés autour de son centre, en gardant sa taille (même convention que
    `cv2.getRotationMatrix2D`) : on applique la rotation inverse aux 4 coins et on prend le rectangle qui les contient,
    limité à l'image."""
    if angle == 0:
        return bbox
    theta = math.radians(-angle)
    a, b = math.cos(theta), math.sin(theta)
    cx, cy = width / 2, height / 2
    xs, ys = [], []
    for x, y in ((bbox[0], bbox[1]), (bbox[2], bbox[1]), (bbox[0], bbox[3]), (bbox[2], bbox[3])):
        xs.append(a * x + b * y + (1 - a) * cx - b * cy)
        ys.append(-b * x + a * y + b * cx + (1 - a) * cy)
    return (max(0.0, min(xs)), max(0.0, min(ys)), min(float(width), max(xs)), min(float(height), max(ys)))


# ---------------------------------------------------------------- tableaux (expérimental)

TABLEAUX_ENV: Final = "DS3_OCR_TABLEAUX"
"""Interrupteur (D119) : `1` reconstruit les tableaux des pages lues par l'OCR et les ajoute à `page.tables`. Absent ou
autre valeur : comportement d'origine, `page.tables` n'est pas touché."""
TABLEAUX_SUFFIX: Final = "tableaux"
"""Ajouté au nom du lecteur (`doc.reader`) quand l'interrupteur est actif."""


def tableaux_enabled() -> bool:
    return os.environ.get(TABLEAUX_ENV, "").strip() == "1"


# ---------------------------------------------------------------- boîtes -> lignes


def _area(b: BBox) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _inside_ratio(small: BBox, big: BBox) -> float:
    inter = (max(small[0], big[0]), max(small[1], big[1]), min(small[2], big[2]), min(small[3], big[3]))
    a = _area(small)
    return _area(inter) / a if a > 0 else 1.0


def clean_boxes(boxes: Sequence[OcrBox]) -> list[OcrBox]:
    """Enlève les textes vides et les doublons de détection contenus dans une boîte plus grande."""
    kept = [OcrBox(b.text.strip(), b.score, b.bbox) for b in boxes if b.text.strip()]
    return [
        b
        for b in kept
        if not any(
            o is not b and _area(o.bbox) > _area(b.bbox) and _inside_ratio(b.bbox, o.bbox) >= CONTAINED_RATIO
            for o in kept
        )
    ]


def _same_row(a: BBox, b: BBox) -> bool:
    overlap = min(a[3], b[3]) - max(a[1], b[1])
    smaller = min(a[3] - a[1], b[3] - b[1])
    return smaller > 0 and overlap / smaller >= SAME_ROW_OVERLAP


@dataclass(frozen=True)
class OcrRow:
    text: str
    bbox: BBox
    confidence: float


# ---------------------------------------------------------------- colonnes (expérimental)

COLONNES_ENV: Final = "DS3_OCR_COLONNES"
"""Interrupteur : `1` coupe une rangée en deux lignes (ou plus) quand un grand blanc horizontal sépare deux boîtes
voisines (deux colonnes de texte, cellules d'un tableau). Absent ou autre valeur : comportement d'origine."""
COLONNES_SUFFIX: Final = "colonnes"
"""Ajouté au nom du lecteur (`doc.reader`) quand l'interrupteur est actif."""
COLUMN_GAP_LINE_HEIGHTS: Final = 3.0
"""Blanc horizontal minimal entre deux boîtes voisines d'une rangée, en hauteurs de ligne (hauteur médiane des boîtes
de la rangée), pour les mettre dans deux colonnes. L'espace entre deux mots est bien plus petit qu'une hauteur."""
TABLE_GAP_LINE_HEIGHTS: Final = 1.0
"""Pour les tableaux seulement (`DS3_OCR_TABLEAUX=1`, D119) : blanc minimal entre deux boîtes voisines pour les mettre
dans deux cases, en hauteurs de ligne. Mesure sur la grille fictive g03 : environ 0,3 hauteur entre deux mots d'un
libellé, environ 1,9 hauteur entre deux montants voisins ; avec 3 hauteurs (`COLUMN_GAP_LINE_HEIGHTS`), les montants
d'une rangée restaient dans une seule case."""


def colonnes_enabled() -> bool:
    return os.environ.get(COLONNES_ENV, "").strip() == "1"


def _row_bbox(row: Sequence[OcrBox]) -> BBox:
    return (
        min(b.bbox[0] for b in row),
        min(b.bbox[1] for b in row),
        max(b.bbox[2] for b in row),
        max(b.bbox[3] for b in row),
    )


def _is_rtl(row: Sequence[OcrBox]) -> bool:
    langs = [detect_language(b.text) for b in row]
    return langs.count("ar") > langs.count("fr")


def split_columns(row: Sequence[OcrBox], gap: float = COLUMN_GAP_LINE_HEIGHTS) -> list[list[OcrBox]]:
    """Coupe une rangée là où le blanc entre deux boîtes voisines dépasse `gap` hauteurs de ligne
    (`COLUMN_GAP_LINE_HEIGHTS` par défaut). Morceaux rendus de gauche à droite ; une rangée sans grand blanc reste
    entière."""
    ordered = sorted(row, key=lambda b: b.bbox[0])
    height = statistics.median(b.bbox[3] - b.bbox[1] for b in ordered)
    parts: list[list[OcrBox]] = [[ordered[0]]]
    right = ordered[0].bbox[2]
    for box in ordered[1:]:
        if height > 0 and box.bbox[0] - right > gap * height:
            parts.append([box])
        else:
            parts[-1].append(box)
        right = max(right, box.bbox[2])
    return parts


def _to_row(row: list[OcrBox]) -> OcrRow:
    row.sort(key=lambda b: b.bbox[0], reverse=_is_rtl(row))
    return OcrRow(ROW_SEPARATOR.join(b.text for b in row), _row_bbox(row), min(b.score for b in row))


def _same_column(a: OcrRow, b: OcrRow) -> bool:
    return min(a.bbox[2], b.bbox[2]) > max(a.bbox[0], b.bbox[0])


def column_order(rows: Sequence[Sequence[OcrRow]]) -> list[OcrRow]:
    """Ordre de lecture des rangées coupées (chaque rangée : ses colonnes dans le sens de lecture).

    Un **bloc** est une suite de rangées voisines coupées en autant de colonnes, chaque colonne recouvrant
    horizontalement la même colonne de la première rangée du bloc (signatures sur deux colonnes, tableau). Un bloc
    est lu colonne par colonne : toute la première colonne de haut en bas, puis la suivante. Une rangée non coupée
    reste à sa place."""
    out: list[OcrRow] = []
    i = 0
    while i < len(rows):
        first = rows[i]
        j = i + 1
        if len(first) > 1:
            while j < len(rows) and len(rows[j]) == len(first) and all(
                    _same_column(cell, top) for cell, top in zip(rows[j], first, strict=True)):
                j += 1
        for c in range(len(first)):
            out.extend(rows[t][c] for t in range(i, j))
        i = j
    return out


def group_rows(boxes: Sequence[OcrBox], columns: bool | None = None,
               gap: float = COLUMN_GAP_LINE_HEIGHTS) -> list[OcrRow]:
    """Regroupe les boîtes en lignes visuelles, de haut en bas.

    Dans une ligne, les morceaux sont lus de gauche à droite, ou de droite à gauche si la ligne a plus
    de morceaux arabes que français (les montants, sans lettres, ne comptent pas). Même règle que
    `pdf_natif.merge_rows`, avec en plus la confiance : le minimum des morceaux (choix prudent).

    `columns` (par défaut : `DS3_OCR_COLONNES=1`) : une rangée coupée par un grand blanc (voir `split_columns`)
    donne une ligne par colonne, chacune avec sa bbox, son sens de lecture et sa confiance (minimum de ses
    morceaux). Les colonnes d'une rangée sont prises dans le sens de lecture de la rangée entière, et un bloc de
    rangées coupées pareil est lu colonne par colonne (voir `column_order`). `gap` : blanc de coupure, en hauteurs
    de ligne (voir `split_columns`).
    """
    rows: list[list[OcrBox]] = []
    for box in sorted(boxes, key=lambda b: (b.bbox[1], b.bbox[0])):
        for row in rows:
            if any(_same_row(box.bbox, other.bbox) for other in row):
                row.append(box)
                break
        else:
            rows.append([box])

    if columns is None:
        columns = colonnes_enabled()
    if not columns:
        out = [_to_row(row) for row in rows]
        out.sort(key=lambda r: (r.bbox[1], r.bbox[0]))
        return out

    rows.sort(key=lambda row: (_row_bbox(row)[1], _row_bbox(row)[0]))
    split: list[list[OcrRow]] = []
    for row in rows:
        parts = split_columns(row, gap)
        if _is_rtl(row):
            parts.reverse()
        split.append([_to_row(part) for part in parts])
    return column_order(split)


def _mean_score(boxes: Sequence[OcrBox]) -> float:
    return sum(b.score for b in boxes) / len(boxes) if boxes else 0.0


LATIN_SURE: Final = 0.95
"""Confiance moyenne minimale pour garder une lecture du modèle latin sans relire la zone en arabe, quand le
document a été retenu « français ». Le modèle latin ne connaît pas les lettres arabes : sur une zone arabe, il
écrit du latin sans sens. Mesuré sur 15 lignes fictives de chaque langue : lignes françaises lues par le modèle
latin, confiance moyenne de 0,983 à 1,000 ; lignes arabes lues par le modèle latin, 0,000 à 0,904, dont 2 sur 15
quand même détectées « fr ». La langue détectée seule ne suffit donc pas ; avec ce seuil, les deux cas sont séparés."""


def _text_of(boxes: Sequence[OcrBox]) -> str:
    return " ".join(b.text for b in boxes)


def read_zone(engine: OcrEngine, image: Image3, lang: LangOption,
              preferred: OcrLang = "ar") -> tuple[list[OcrBox], OcrLang]:
    """Lit une image et renvoie les boîtes avec la langue du modèle retenu.

    Mode « auto » : on lit d'abord avec le modèle de la langue **retenue pour le document** (`preferred`) :
    - `preferred = "ar"` (par défaut) : le modèle arabe connaît aussi les lettres latines et les chiffres ; si le
      texte lu est surtout latin, on relit avec le modèle latin (accents français) et on garde la lecture dont la
      confiance moyenne est la plus haute ;
    - `preferred = "fr"` : on garde la lecture latine si elle est détectée « fr » avec une confiance moyenne d'au
      moins `LATIN_SURE` ; sinon la zone est peut-être de l'autre langue, et on la relit avec le modèle arabe.
    Une seule lecture par zone dans le cas courant ; une relecture seulement si la zone semble de l'autre langue.
    """
    if lang != "auto":
        return clean_boxes(engine.recognize(image, lang)), lang
    if preferred == "fr":
        latin = clean_boxes(engine.recognize(image, "fr"))
        if detect_language(_text_of(latin)) == "fr" and _mean_score(latin) >= LATIN_SURE:
            return latin, "fr"
        arabic = clean_boxes(engine.recognize(image, "ar"))
    else:
        arabic = clean_boxes(engine.recognize(image, "ar"))
        if detect_language(_text_of(arabic)) != "fr":
            return arabic, "ar"
        latin = clean_boxes(engine.recognize(image, "fr"))
    if detect_language(_text_of(arabic)) != "fr":  # zone arabe (ou vide) : le modèle arabe gagne
        return arabic, "ar"
    return (latin, "fr") if _mean_score(latin) > _mean_score(arabic) else (arabic, "ar")


def read_zone_boxes(engine: OcrEngine, image: Image3, lang: LangOption) -> list[OcrBox]:
    """Lit une image seule (langue retenue : arabe d'abord). Voir `read_zone`."""
    return read_zone(engine, image, lang)[0]


# ---------------------------------------------------------------- cœur commun


def _next_line_number(page: PageContent) -> int:
    numbers = [int(m.group(2)) for line in page.lines if (m := _LINE_ID.match(line.line_id))]
    return max(numbers, default=0) + 1


def to_pdf_bbox(zone: BBox, pixel_bbox: BBox, dpi: float) -> BBox:
    """Pixels de l'image rendue -> points PDF de la page."""
    scale = 72.0 / dpi
    x0, y0, x1, y1 = pixel_bbox
    return (
        round(zone[0] + x0 * scale, 1),
        round(zone[1] + y0 * scale, 1),
        round(zone[0] + x1 * scale, 1),
        round(zone[1] + y1 * scale, 1),
    )


def _top_left(line: TextLine) -> tuple[float, float]:
    """(haut, gauche) d'une ligne ; une ligne sans bbox (DOCX, jamais passé par l'OCR) compte comme en haut à gauche."""
    return (line.bbox[1], line.bbox[0]) if line.bbox is not None else (0.0, 0.0)


def merge_by_position(existing: Sequence[TextLine], added: Sequence[TextLine],
                      keep_order: bool = False) -> list[TextLine]:
    """Insère les lignes OCR à leur place verticale parmi les lignes déjà présentes (texte natif).

    Gemini reçoit ainsi le texte de la page dans l'ordre de lecture, de haut en bas. L'ordre des lignes existantes
    entre elles n'est jamais modifié (le lecteur natif a déjà rangé les siennes), et aucun `line_id` ne change :
    les citations restent justes. À hauteur égale, la ligne existante passe en premier.

    `keep_order` (colonnes, `DS3_OCR_COLONNES=1`) : les lignes OCR gardent l'ordre donné (les colonnes d'une même
    rangée, dans le sens de lecture) au lieu d'être triées par position.
    """
    pending = list(added) if keep_order else sorted(added, key=_top_left)
    out: list[TextLine] = []
    i = 0
    for line in existing:
        while i < len(pending) and _top_left(pending[i])[0] < _top_left(line)[0]:
            out.append(pending[i])
            i += 1
        out.append(line)
    out.extend(pending[i:])
    return out


@dataclass
class _Stats:
    zones_read: int = 0
    lines_added: int = 0
    empty_zones: list[str] = field(default_factory=list)
    failed_zones: list[str] = field(default_factory=list)
    document_lang: OcrLang | None = None
    reread_boxes: int = 0
    reread_kept: int = 0
    reread_failed: list[str] = field(default_factory=list)
    pretreated: int = 0
    deskewed: int = 0
    pretreat_failed: list[str] = field(default_factory=list)
    tables: int = 0
    tables_failed: list[str] = field(default_factory=list)


Renderer = Callable[[PendingZone], tuple[Image3, float]]


def _zone_tables(page_number: int, zone: PendingZone, boxes: Sequence[OcrBox], image: Image3, dpi: float,
                 angle: float, stats: _Stats) -> list[Table]:
    """Tableaux d'une zone (`DS3_OCR_TABLEAUX=1`, D119).

    Les cases sont construites sur l'image lue, où les rangées sont horizontales (image redressée si
    `DS3_OCR_PRETRAITEMENT=1`) : rangées coupées en cases avec `TABLE_GAP_LINE_HEIGHTS`, en pixels. Ensuite seulement,
    la bbox de chaque case et du tableau est ramenée dans l'image d'origine (`unrotate_bbox`) puis en points PDF. Ramener
    les morceaux avant la reconstruction agrandirait leurs rectangles et fusionnerait des rangées voisines."""
    from src.document_intelligence.reading.tableaux import detecter_tableaux

    height_px, width_px = image.shape[:2]

    def back(bbox: BBox) -> BBox:
        return to_pdf_bbox(zone.bbox, unrotate_bbox(bbox, angle, width_px, height_px), dpi)

    pieces = [
        TextLine(line_id=f"p{page_number}_c{k}", page=page_number, text=r.text, bbox=r.bbox,
                 confidence=round(min(1.0, max(0.0, r.confidence)), 4), source="ocr", language=detect_language(r.text))
        for k, r in enumerate(group_rows(boxes, True, TABLE_GAP_LINE_HEIGHTS), start=1)
    ]
    try:
        found = detecter_tableaux(PageContent(page=page_number, width=width_px, height=height_px, kind="image",
                                              lines=pieces))
    except Exception as exc:  # noqa: BLE001 — sans tableaux, les lignes de la zone restent valables
        stats.tables_failed.append(f"{zone.zone_id} ({type(exc).__name__})")
        return []
    return [t.model_copy(update={"bbox": back(t.bbox),
                                 "cells": [c.model_copy(update={"bbox": back(c.bbox)}) for c in t.cells]})
            for t in found]


def _reader_suffix() -> str:
    suffix = f"{READER_SUFFIX}+{CHIFFRES_FT_SUFFIX}" if chiffres_ft_enabled() else READER_SUFFIX
    suffix = f"{suffix}+{COLONNES_SUFFIX}" if colonnes_enabled() else suffix
    suffix = f"{suffix}+{PRETRAITEMENT_SUFFIX}" if pretraitement_enabled() else suffix
    return f"{suffix}+{TABLEAUX_SUFFIX}" if tableaux_enabled() else suffix


def _ocr_pages(doc: IntermediateDocument, render: Renderer, engine: OcrEngine, lang: LangOption,
               crop_reader: CropReader | None = None) -> _Stats:
    """Lit toutes les zones en attente de `doc` (modifié en place) et renvoie le bilan.

    Mode « auto » : la langue est retenue **une fois par document**, d'après la première zone où l'OCR lit du
    texte ; les zones suivantes sont lues d'abord dans cette langue (voir `read_zone`). Un document français ne
    paie donc la double lecture que sur sa première zone, au lieu de toutes.

    Si `DS3_OCR_CHIFFRES_FT=1` : les boîtes des zones lues en arabe sont relues par `crop_reader` (par défaut le
    modèle de `DS3_OCR_AR_REC_DIR`, voir `reread_digits`). Interrupteur absent : `crop_reader` est ignoré.

    Si `DS3_OCR_PRETRAITEMENT=1` : chaque image est prétraitée avant la lecture (voir `pretraiter_image`), et les
    lignes sont regroupées sur l'image redressée, puis la bbox de chaque ligne est ramenée dans l'image d'origine
    (voir `unrotate_bbox`). Un échec du prétraitement garde l'image
    d'origine pour cette zone.
    """
    stats = _Stats()
    columns = colonnes_enabled()
    pretreat = pretraitement_enabled()
    tables = tableaux_enabled()
    reader: CropReader | None = None
    reader_error: str | None = None
    if chiffres_ft_enabled():
        try:
            reader = crop_reader or default_crop_reader()
        except Exception as exc:  # noqa: BLE001 — sans modèle fine-tuné, on garde la lecture de production
            reader_error = type(exc).__name__
    preferred: OcrLang = "ar"
    for page in doc.pages:
        remaining: list[PendingZone] = []
        added: list[TextLine] = []
        found_tables: list[Table] = []  # tableaux des zones de la page (DS3_OCR_TABLEAUX=1)
        number = _next_line_number(page)
        for zone in sorted(page.pending_zones, key=lambda z: (z.bbox[1], z.bbox[0])):
            angle = 0.0
            try:
                image, dpi = render(zone)
                if pretreat:
                    try:
                        image, angle = pretraiter_image(image)
                        stats.pretreated += 1
                        stats.deskewed += angle != 0
                    except Exception as exc:  # noqa: BLE001 — sans prétraitement, la lecture d'origine reste valable
                        stats.pretreat_failed.append(f"{zone.zone_id} ({type(exc).__name__})")
                boxes, used = read_zone(engine, image, lang, preferred)
            except Exception as exc:  # noqa: BLE001 — un échec d'OCR ne doit pas faire perdre le reste du document
                stats.failed_zones.append(f"{zone.zone_id} ({type(exc).__name__})")
                remaining.append(zone)
                continue
            if reader is not None and used == "ar" and boxes:
                try:
                    boxes, kept = reread_digits(reader, image, boxes)
                    stats.reread_boxes += len(boxes)
                    stats.reread_kept += kept
                except Exception as exc:  # noqa: BLE001 — la lecture de production de la zone reste valable
                    stats.reread_failed.append(f"{zone.zone_id} ({type(exc).__name__})")
            rows = group_rows(boxes, columns)  # sur l'image lue (redressée si prétraitée) : lignes horizontales
            if angle:  # puis chaque ligne entière est ramenée dans l'image d'origine (pas chaque boîte : voir D117)
                height_px, width_px = image.shape[:2]
                rows = [OcrRow(r.text, unrotate_bbox(r.bbox, angle, width_px, height_px), r.confidence) for r in rows]
            if not rows:
                stats.empty_zones.append(zone.zone_id)
                remaining.append(zone)
                continue
            if tables:  # cases construites sur l'image lue (redressée si prétraitée), puis ramenées : voir D119
                found_tables.extend(_zone_tables(page.page, zone, boxes, image, dpi, angle, stats))
            if lang == "auto" and stats.document_lang is None:
                stats.document_lang = preferred = used
            for row in rows:
                added.append(
                    TextLine(
                        line_id=f"p{page.page}_l{number}",
                        page=page.page,
                        text=row.text,
                        bbox=to_pdf_bbox(zone.bbox, row.bbox, dpi),
                        confidence=round(min(1.0, max(0.0, row.confidence)), 4),
                        source="ocr",
                        language=detect_language(row.text),
                    )
                )
                number += 1
                stats.lines_added += 1
            stats.zones_read += 1
        page.lines = merge_by_position(page.lines, added, keep_order=columns)  # ordre de lecture, line_id inchangés
        page.pending_zones = [z for z in page.pending_zones if z in remaining]
        if found_tables:
            start = len(page.tables)
            page.tables = [*page.tables, *(t.model_copy(update={"table_id": f"p{page.page}_t{start + k}"})
                                           for k, t in enumerate(found_tables, start=1))]
            stats.tables += len(found_tables)

    retained = f" ; langue retenue pour le document : {stats.document_lang}" if stats.document_lang else ""
    doc.warnings.append(
        f"OCR ({engine.name}) : {stats.zones_read} zone(s) lue(s), {stats.lines_added} ligne(s) ajoutée(s){retained}."
    )
    if stats.empty_zones:
        doc.warnings.append(
            f"OCR : aucun texte lu dans les zones {stats.empty_zones} ; elles restent en attente (rien n'est deviné)."
        )
    if stats.failed_zones:
        doc.warnings.append(f"OCR : échec de lecture des zones {stats.failed_zones} ; elles restent en attente.")
    if pretreat:
        doc.warnings.append(
            f"OCR expérimental ({PRETRAITEMENT_ENV}=1) : {stats.pretreated} image(s) prétraitée(s) (redressement, "
            f"débruitage, contraste), dont {stats.deskewed} redressée(s) ; positions ramenées dans l'image d'origine."
        )
        if stats.pretreat_failed:
            doc.warnings.append(
                f"OCR expérimental : échec du prétraitement des zones {stats.pretreat_failed} ; image d'origine lue."
            )
    if tables:
        doc.warnings.append(
            f"OCR expérimental ({TABLEAUX_ENV}=1) : {stats.tables} tableau(x) reconstruit(s) case par case "
            "dans page.tables ; lignes inchangées."
        )
        if stats.tables_failed:
            doc.warnings.append(f"OCR expérimental : échec de la reconstruction des tableaux ({stats.tables_failed}).")
    if chiffres_ft_enabled():
        if reader is None:
            doc.warnings.append(
                f"OCR expérimental ({CHIFFRES_FT_ENV}=1) : modèle fine-tuné indisponible ({reader_error}, voir "
                f"{AR_REC_DIR_ENV}) ; lecture de production gardée partout."
            )
        else:
            doc.warnings.append(
                f"OCR expérimental ({CHIFFRES_FT_ENV}=1) : boîtes arabes relues par le modèle fine-tuné ; "
                f"{stats.reread_kept} lecture(s) fine-tunée(s) retenue(s) pour leurs chiffres sur "
                f"{stats.reread_boxes} boîte(s) relue(s). Lecture non validée pour la production."
            )
        if stats.reread_failed:
            doc.warnings.append(
                f"OCR expérimental : échec de relecture des zones {stats.reread_failed} ; lecture de production gardée."
            )
    return stats


def _pixmap_to_bgr(pix: pymupdf.Pixmap) -> Image3:
    rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3]
    return np.ascontiguousarray(rgb[:, :, ::-1])


def render_zone(page: pymupdf.Page, zone: PendingZone, dpi: int = OCR_DPI) -> Image3:
    """Rend une zone de page PDF en image BGR, à DPI constant."""
    pix = page.get_pixmap(dpi=dpi, clip=pymupdf.Rect(zone.bbox), colorspace=pymupdf.csRGB, alpha=False)
    return _pixmap_to_bgr(pix)


# ---------------------------------------------------------------- API publique


def ocr_pending_zones(
    doc: IntermediateDocument,
    pdf_path: Path,
    engine: OcrEngine | None = None,
    lang: LangOption = "auto",
    dpi: int = OCR_DPI,
    crop_reader: CropReader | None = None,
) -> IntermediateDocument:
    """Passe à l'OCR toutes les zones en attente d'un document PDF ; renvoie un nouveau document.

    Le document d'entrée n'est pas modifié. Les zones lues sont retirées de `pending_zones`, les zones
    vides y restent avec un avertissement.
    """
    out = doc.model_copy(deep=True)
    engine = engine or default_engine()
    if not any(page.pending_zones for page in out.pages):
        return out
    with pymupdf.open(pdf_path) as pdf:

        def render(zone: PendingZone) -> tuple[Image3, float]:
            return render_zone(pdf[zone.page - 1], zone, dpi), float(dpi)

        _ocr_pages(out, render, engine, lang, crop_reader)
    out.reader = f"{out.reader}+{_reader_suffix()}"
    return out


def _image_dpi(img: Image.Image) -> float:
    dpi = img.info.get("dpi")
    if isinstance(dpi, tuple) and dpi and float(dpi[0]) >= 50:
        return float(dpi[0])
    return float(DEFAULT_DPI)


def read_image(
    path: Path,
    engine: OcrEngine | None = None,
    lang: LangOption = "auto",
    document_id: str | None = None,
    crop_reader: CropReader | None = None,
) -> IntermediateDocument:
    """Lit une image PNG/JPG comme une page entière.

    La page mesure `pixels * 72 / dpi` points (DPI lu dans le fichier, 300 par défaut), pour que les
    bbox soient dans la même unité que pour un PDF.
    """
    if path.suffix.lower() not in IMAGE_EXTENSIONS:
        raise ValueError(f"Extension non supportée par read_image : {path.suffix}")
    with Image.open(path) as img:
        dpi = _image_dpi(img)
        rgb = np.asarray(img.convert("RGB"), dtype=np.uint8)
    bgr: Image3 = np.ascontiguousarray(rgb[:, :, ::-1])
    height_px, width_px = bgr.shape[:2]
    width, height = round(width_px * 72 / dpi, 1), round(height_px * 72 / dpi, 1)
    zone = PendingZone(zone_id="p1_z1", page=1, bbox=(0.0, 0.0, width, height), reason="image")
    doc = IntermediateDocument(
        document_id=document_id or path.stem,
        file_name=path.name,
        page_count=1,
        reader=f"{IMAGE_READER_NAME}+{_reader_suffix()}",
        pages=[PageContent(page=1, width=width, height=height, kind="image", pending_zones=[zone])],
    )
    _ocr_pages(doc, lambda _zone: (bgr, dpi), engine or default_engine(), lang, crop_reader)
    return doc


def read_document(path: Path, lang: LangOption = "auto", engine: OcrEngine | None = None,
                  crop_reader: CropReader | None = None) -> IntermediateDocument:
    """PDF : texte natif (partie B) puis OCR des zones en attente ; image : OCR de toute l'image."""
    if path.suffix.lower() in IMAGE_EXTENSIONS:
        return read_image(path, engine=engine, lang=lang, crop_reader=crop_reader)
    return ocr_pending_zones(read_pdf(path), path, engine=engine, lang=lang, crop_reader=crop_reader)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Lit un PDF (natif + OCR) ou une image (OCR).")
    parser.add_argument("source", type=Path)
    parser.add_argument("--lang", choices=["auto", "ar", "fr"], default="auto")
    parser.add_argument("--json", type=Path, help="Écrit la représentation complète dans ce fichier.")
    args = parser.parse_args(argv)

    doc = read_document(args.source, lang=args.lang)
    print(doc.full_text())
    for warning in doc.warnings:
        print(f"\n⚠ {warning}")
    if args.json:
        args.json.write_text(doc.model_dump_json(indent=2), encoding="utf-8")
        print(f"\nReprésentation complète écrite dans {args.json}")


if __name__ == "__main__":
    main()
