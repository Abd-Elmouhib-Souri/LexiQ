"""Colonnes expérimentales (`DS3_OCR_COLONNES`) : une rangée coupée par un grand blanc donne une ligne par colonne.

Données FICTIVES ; aucun modèle chargé (faux moteur). On vérifie que :
- interrupteur absent (ou autre valeur que `1`) : la sortie est identique à celle d'avant ;
- interrupteur actif : deux colonnes séparées par un grand blanc donnent deux lignes, chacune avec sa bbox, son sens
  de lecture et sa confiance (minimum de ses morceaux) ;
- une ligne normale (espaces entre mots) n'est pas coupée ;
- le cache OCR (D42) garde le résultat « colonnes » sous une autre clé.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("numpy")
pytest.importorskip("PIL")

import numpy as np
from PIL import Image

from src.document_intelligence.intermediate import IntermediateDocument, TextLine
from src.document_intelligence.reading import ocr, ocr_cache
from src.document_intelligence.reading.ocr import (
    COLONNES_ENV,
    COLUMN_GAP_LINE_HEIGHTS,
    READER_SUFFIX,
    Image3,
    OcrBox,
    OcrLang,
    group_rows,
    merge_by_position,
    read_image,
    split_columns,
)
from src.document_intelligence.reading.pdf_natif import ROW_SEPARATOR

# Signatures fictives sur deux colonnes, à la même hauteur (boîtes de 40 px de haut, blanc de 600 px entre les deux).
RIGHT_A = OcrBox("عن المنظمات", 0.95, (1500.0, 100.0, 1800.0, 140.0))
RIGHT_B = OcrBox("النقابية للعمال", 0.90, (1180.0, 102.0, 1480.0, 142.0))
LEFT_A = OcrBox("عن المنظمات", 0.97, (300.0, 101.0, 580.0, 141.0))
LEFT_B = OcrBox("النقابية للأعراف", 0.85, (20.0, 100.0, 290.0, 140.0))
TWO_COLUMNS = [LEFT_B, RIGHT_A, LEFT_A, RIGHT_B]

# Ligne normale : trois mots, espaces de 15 px (bien moins d'une hauteur de ligne).
NORMAL = [
    OcrBox("الفصل", 0.99, (700.0, 300.0, 800.0, 340.0)),
    OcrBox("الأول", 0.98, (585.0, 301.0, 685.0, 341.0)),
    OcrBox("أحكام", 0.97, (470.0, 300.0, 570.0, 340.0)),
]

# Rangée mixte : une colonne française à gauche, une colonne arabe à droite (cas qui mélangeait le sens de lecture).
MIXED = [
    OcrBox("Article", 0.99, (20.0, 500.0, 160.0, 540.0)),
    OcrBox("premier", 0.98, (175.0, 500.0, 330.0, 540.0)),
    OcrBox("الفصل", 0.96, (1400.0, 500.0, 1520.0, 540.0)),
    OcrBox("الأول", 0.94, (1280.0, 501.0, 1385.0, 541.0)),
    OcrBox("من", 0.93, (1200.0, 500.0, 1265.0, 540.0)),
]


class FakeEngine:
    name = "fake"

    def __init__(self, boxes: list[OcrBox]) -> None:
        self.boxes = boxes

    def recognize(self, image: Image3, lang: OcrLang) -> list[OcrBox]:
        return list(self.boxes)


@pytest.fixture()
def png(tmp_path: Path) -> Path:
    path = tmp_path / "page.png"
    Image.fromarray(np.full((600, 1850, 3), 230, dtype=np.uint8)).save(path, dpi=(300, 300))
    return path


@pytest.fixture(autouse=True)
def _switch_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(COLONNES_ENV, raising=False)
    monkeypatch.delenv(ocr.CHIFFRES_FT_ENV, raising=False)


def _read(png: Path, boxes: list[OcrBox]) -> IntermediateDocument:
    return read_image(png, engine=FakeEngine(boxes), lang="ar")


# ---------------------------------------------------------------- interrupteur absent


@pytest.mark.parametrize("value", [None, "0", "", "oui"])
def test_switch_off_output_is_identical(png: Path, monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    boxes = TWO_COLUMNS + NORMAL + MIXED
    before = _read(png, boxes)
    assert before.reader.endswith(READER_SUFFIX)
    # Comportement d'avant : les deux colonnes forment une seule ligne, lue de droite à gauche.
    assert before.pages[0].lines[0].text == ROW_SEPARATOR.join(
        b.text for b in (RIGHT_A, RIGHT_B, LEFT_A, LEFT_B))
    assert before.pages[0].lines[0].confidence == 0.85
    if value is not None:
        monkeypatch.setenv(COLONNES_ENV, value)
    after = _read(png, boxes)
    assert after.model_dump() == before.model_dump()
    assert group_rows(boxes) == group_rows(boxes, columns=False)


# ---------------------------------------------------------------- interrupteur actif


def test_two_columns_become_two_lines(png: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(COLONNES_ENV, "1")
    doc = _read(png, TWO_COLUMNS)
    right, left = doc.pages[0].lines
    assert right.text == f"{RIGHT_A.text}{ROW_SEPARATOR}{RIGHT_B.text}"  # colonne de droite d'abord (arabe)
    assert left.text == f"{LEFT_A.text}{ROW_SEPARATOR}{LEFT_B.text}"
    assert right.confidence == 0.9 and left.confidence == 0.85  # minimum de ses propres morceaux
    scale = 72 / 300
    assert right.bbox == (round(1180 * scale, 1), round(100 * scale, 1), round(1800 * scale, 1), round(142 * scale, 1))
    assert left.bbox == (round(20 * scale, 1), round(100 * scale, 1), round(580 * scale, 1), round(141 * scale, 1))
    assert [line.line_id for line in doc.pages[0].lines] == ["p1_l1", "p1_l2"]
    assert doc.reader.endswith(f"{READER_SUFFIX}+{ocr.COLONNES_SUFFIX}")


def test_normal_line_is_not_split() -> None:
    rows = group_rows(NORMAL, columns=True)
    assert rows == group_rows(NORMAL, columns=False)
    assert len(rows) == 1 and rows[0].text == ROW_SEPARATOR.join(["الفصل", "الأول", "أحكام"])
    assert len(split_columns(NORMAL)) == 1


def test_each_column_keeps_its_own_reading_direction() -> None:
    before = group_rows(MIXED, columns=False)
    assert len(before) == 1  # avant : une ligne, toute en droite à gauche (le français est retourné)
    assert before[0].text.startswith("الفصل") and before[0].text.endswith(f"premier{ROW_SEPARATOR}Article")
    arabic, french = group_rows(MIXED, columns=True)
    assert arabic.text == ROW_SEPARATOR.join(["الفصل", "الأول", "من"])
    assert french.text == ROW_SEPARATOR.join(["Article", "premier"])
    assert arabic.confidence == 0.93 and french.confidence == 0.98


def test_gap_threshold_in_line_heights() -> None:
    height = 40.0
    near = [OcrBox("أ", 0.9, (0.0, 0.0, 100.0, height)),
            OcrBox("ب", 0.9, (100.0 + COLUMN_GAP_LINE_HEIGHTS * height, 0.0, 300.0 + COLUMN_GAP_LINE_HEIGHTS * height,
                              height))]
    assert len(split_columns(near)) == 1  # blanc égal au seuil : pas coupé
    far = [near[0], OcrBox("ب", 0.9, (near[1].bbox[0] + 1, 0.0, near[1].bbox[2] + 1, height))]
    assert len(split_columns(far)) == 2


def test_overlapping_box_does_not_open_a_false_gap() -> None:
    """Le blanc se mesure depuis le bord droit le plus avancé de la colonne, pas depuis la boîte précédente."""
    boxes = [OcrBox("طويل", 0.9, (0.0, 0.0, 1000.0, 40.0)), OcrBox("قصير", 0.9, (10.0, 2.0, 60.0, 38.0)),
             OcrBox("بعد", 0.9, (1010.0, 0.0, 1100.0, 40.0))]
    assert len(split_columns(boxes)) == 1


def test_rows_stay_top_to_bottom_and_columns_follow_each_other() -> None:
    rows = group_rows(TWO_COLUMNS + NORMAL, columns=True)
    assert [r.text for r in rows] == [
        f"{RIGHT_A.text}{ROW_SEPARATOR}{RIGHT_B.text}",
        f"{LEFT_A.text}{ROW_SEPARATOR}{LEFT_B.text}",
        ROW_SEPARATOR.join(["الفصل", "الأول", "أحكام"]),
    ]


def _signature_row(y: float, right: str, left: str) -> list[OcrBox]:
    return [OcrBox(right, 0.9, (1300.0, y, 1800.0, y + 40)), OcrBox(left, 0.8, (20.0, y, 520.0, y + 40))]


def test_block_of_two_columns_is_read_column_by_column() -> None:
    """Signatures fictives : la colonne de droite de haut en bas, puis celle de gauche ; la ligne d'après reste."""
    boxes = (_signature_row(100, "عن العمال", "عن الأعراف") + _signature_row(160, "الكاتب العام", "الرئيس")
             + _signature_row(220, "فلان", "فلتان") + NORMAL)
    assert [r.text for r in group_rows(boxes, columns=True)] == [
        "عن العمال", "الكاتب العام", "فلان", "عن الأعراف", "الرئيس", "فلتان",
        ROW_SEPARATOR.join(["الفصل", "الأول", "أحكام"]),
    ]
    # Éteint : une ligne par rangée, les deux colonnes mêlées rangée par rangée.
    assert [r.text for r in group_rows(boxes)][:3] == [
        f"عن العمال{ROW_SEPARATOR}عن الأعراف", f"الكاتب العام{ROW_SEPARATOR}الرئيس", f"فلان{ROW_SEPARATOR}فلتان"]


def test_block_stops_when_columns_no_longer_line_up() -> None:
    shifted = [OcrBox("أ", 0.9, (900.0, 160.0, 1000.0, 200.0)), OcrBox("ب", 0.9, (550.0, 160.0, 650.0, 200.0))]
    rows = group_rows(_signature_row(100, "يمين", "يسار") + shifted, columns=True)
    assert [r.text for r in rows] == ["يمين", "يسار", "أ", "ب"]


def test_merge_keeps_column_order_only_when_asked() -> None:
    def line(n: int, y: float, x: float) -> TextLine:
        return TextLine(line_id=f"p1_l{n}", page=1, text=f"l{n}", bbox=(x, y, x + 10, y + 5), confidence=1.0,
                        source="ocr", language="ar")

    right, left = line(1, 10.2, 300.0), line(2, 10.0, 20.0)  # colonne de gauche un peu plus haute
    native = [line(9, 50.0, 0.0)]
    assert [x.line_id for x in merge_by_position(native, [right, left])] == ["p1_l2", "p1_l1", "p1_l9"]
    assert [x.line_id for x in merge_by_position(native, [right, left], keep_order=True)] == [
        "p1_l1", "p1_l2", "p1_l9"]


# ---------------------------------------------------------------- cache OCR (D42)


def test_cache_key_changes_only_when_the_switch_is_on(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ocr_cache.COLONNES_ENV == COLONNES_ENV
    off = ocr_cache.version_code()
    assert off == ocr_cache.version_code(ocr_cache.CACHE_VERSION)  # inchangé par rapport à avant
    monkeypatch.setenv(COLONNES_ENV, "1")
    on = ocr_cache.version_code()
    assert on != off
    monkeypatch.setenv(ocr.CHIFFRES_FT_ENV, "1")
    assert ocr_cache.version_code() not in (off, on)
