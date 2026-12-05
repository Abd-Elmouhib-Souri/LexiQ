"""Relecture expérimentale des chiffres par le modèle fine-tuné (`DS3_OCR_CHIFFRES_FT`), avec de faux moteurs.

Données FICTIVES ; aucun modèle chargé. On vérifie que :
- interrupteur absent : la sortie est identique à celle d'avant (le lecteur fine-tuné n'est jamais appelé) ;
- interrupteur actif : les chiffres viennent de la lecture fine-tunée, les lettres de la production sinon ;
  la confiance de la ligne reste le minimum des morceaux retenus ; un avertissement est écrit.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

pytest.importorskip("numpy")
pytest.importorskip("PIL")

import numpy as np
from PIL import Image

from src.document_intelligence.intermediate import IntermediateDocument
from src.document_intelligence.reading import ocr, ocr_cache
from src.document_intelligence.reading.ocr import (
    AR_REC_DIR_ENV,
    CHIFFRES_FT_ENV,
    READER_SUFFIX,
    Image3,
    OcrBox,
    OcrLang,
    crop_box,
    pick_digits,
    read_image,
)
from src.document_intelligence.reading.pdf_natif import ROW_SEPARATOR

# Ligne arabe fictive : la production perd le chiffre (« الفصل 6 يجري » lu « الفصل يجري »).
# Boîtes de largeurs différentes : le faux lecteur fine-tuné reconnaît chaque morceau à sa largeur.
DIGIT_BOX = OcrBox("الفصل يجري", 0.91, (300.0, 10.0, 500.0, 50.0))  # 200 px de large
LETTER_BOX = OcrBox("العمل بهذا الأمر", 0.97, (20.0, 10.0, 280.0, 50.0))  # 260 px
FT_READS = {200: ("الفصل 6 يجري", 0.83), 260: ("العمل بهذاالأمر", 0.99)}  # 2e : espace perdu, aucun chiffre


class FakeEngine:
    name = "fake"

    def __init__(self, boxes: list[OcrBox]) -> None:
        self.boxes = boxes
        self.calls: list[OcrLang] = []

    def recognize(self, image: Image3, lang: OcrLang) -> list[OcrBox]:
        self.calls.append(lang)
        return list(self.boxes)


class FakeCropReader:
    def __init__(self, reads: dict[int, tuple[str, float]] | None = None) -> None:
        self.reads = FT_READS if reads is None else reads
        self.widths: list[int] = []

    def read_crops(self, crops: Sequence[Image3]) -> list[tuple[str, float]]:
        self.widths += [c.shape[1] for c in crops]
        return [self.reads.get(c.shape[1], ("", 0.0)) for c in crops]


class BrokenCropReader:
    def read_crops(self, crops: Sequence[Image3]) -> list[tuple[str, float]]:
        raise RuntimeError("plantage du modèle")


@pytest.fixture()
def png(tmp_path: Path) -> Path:
    path = tmp_path / "ligne.png"
    Image.fromarray(np.full((60, 520, 3), 230, dtype=np.uint8)).save(path, dpi=(300, 300))
    return path


@pytest.fixture(autouse=True)
def _switch_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CHIFFRES_FT_ENV, raising=False)
    monkeypatch.delenv(AR_REC_DIR_ENV, raising=False)


def _read(png: Path, boxes: list[OcrBox], reader: object | None = None) -> IntermediateDocument:
    return read_image(png, engine=FakeEngine(boxes), crop_reader=reader)  # type: ignore[arg-type]


# ---------------------------------------------------------------- interrupteur absent


@pytest.mark.parametrize("value", [None, "0", "", "oui"])
def test_switch_off_output_is_identical_and_reader_never_called(png: Path, monkeypatch: pytest.MonkeyPatch,
                                                                value: str | None) -> None:
    before = _read(png, [DIGIT_BOX, LETTER_BOX])  # comportement d'avant : aucun lecteur fine-tuné
    if value is not None:
        monkeypatch.setenv(CHIFFRES_FT_ENV, value)
    reader = FakeCropReader()
    after = _read(png, [DIGIT_BOX, LETTER_BOX], reader)
    assert after.model_dump() == before.model_dump()
    assert reader.widths == []
    assert after.reader.endswith(f"+{READER_SUFFIX}")
    assert not any("expérimental" in w for w in after.warnings)


def test_switch_off_never_looks_for_the_model(png: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail() -> None:
        raise AssertionError("le modèle fine-tuné ne doit pas être chargé")

    monkeypatch.setattr(ocr, "default_crop_reader", fail)
    assert _read(png, [DIGIT_BOX]).pages[0].lines[0].text == DIGIT_BOX.text


# ---------------------------------------------------------------- interrupteur actif


def test_switch_on_takes_digits_from_finetuned_and_keeps_production_letters(png: Path,
                                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CHIFFRES_FT_ENV, "1")
    reader = FakeCropReader()
    doc = _read(png, [DIGIT_BOX, LETTER_BOX], reader)
    [line] = doc.pages[0].lines
    # ligne arabe lue de droite à gauche : boîte de droite (chiffre repris) puis boîte de gauche (production gardée)
    assert line.text == ROW_SEPARATOR.join(["الفصل 6 يجري", "العمل بهذا الأمر"])
    assert line.confidence == 0.83  # minimum des morceaux retenus : 0,83 (fine-tuné) et 0,97 (production)
    assert sorted(reader.widths) == [200, 260]
    assert doc.reader.endswith(f"+{READER_SUFFIX}+chiffres_ft")
    [warning] = [w for w in doc.warnings if "expérimental" in w]
    assert CHIFFRES_FT_ENV in warning and "1 lecture(s) fine-tunée(s) retenue(s)" in warning
    assert "2 boîte(s) relue(s)" in warning


def test_switch_on_keeps_production_when_finetuned_adds_no_digit(png: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CHIFFRES_FT_ENV, "1")
    with_digit = OcrBox("الفصل 6 يجري", 0.95, DIGIT_BOX.bbox)  # la production a déjà le chiffre
    doc = _read(png, [with_digit], FakeCropReader({200: ("الفصل 6يجري", 0.99)}))
    assert doc.pages[0].lines[0].text == "الفصل 6 يجري"
    assert doc.pages[0].lines[0].confidence == 0.95


def test_french_zone_is_not_reread(png: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CHIFFRES_FT_ENV, "1")
    reader = FakeCropReader()
    doc = read_image(png, engine=FakeEngine([OcrBox("Salaire de base", 0.99, (20, 10, 220, 50))]), lang="fr",
                     crop_reader=reader)
    assert reader.widths == []
    assert doc.pages[0].lines[0].text == "Salaire de base"


def test_missing_model_keeps_production_with_a_warning(png: Path, monkeypatch: pytest.MonkeyPatch,
                                                       tmp_path: Path) -> None:
    monkeypatch.setenv(CHIFFRES_FT_ENV, "1")
    monkeypatch.setenv(AR_REC_DIR_ENV, str(tmp_path / "absent"))
    before_text = DIGIT_BOX.text
    doc = _read(png, [DIGIT_BOX])
    assert doc.pages[0].lines[0].text == before_text
    assert any("modèle fine-tuné indisponible (ValueError" in w for w in doc.warnings)


def test_reread_failure_keeps_production_reading(png: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CHIFFRES_FT_ENV, "1")
    doc = _read(png, [DIGIT_BOX], BrokenCropReader())
    assert doc.pages[0].lines[0].text == DIGIT_BOX.text
    assert doc.pages[0].pending_zones == []
    assert any("échec de relecture des zones ['p1_z1 (RuntimeError)']" in w for w in doc.warnings)


# ---------------------------------------------------------------- règles unitaires


@pytest.mark.parametrize(("production", "finetuned", "kept"), [
    ("عدد لسنة", "عدد 27 لسنة", "ft"),
    ("عدد 2 لسنة", "عدد 27 لسنة", "ft"),  # un chiffre de plus (compté en nombre)
    ("عدد 27 لسنة", "عدد27 لسنة", "prod"),  # mêmes chiffres : la production garde ses espaces
    ("عدد 27 لسنة", "عدد لسنة", "prod"),
    ("الأمر", "الامر", "prod"),  # aucun chiffre : la production garde ses lettres
    ("عدد لسنة", "", "prod"),
])
def test_pick_digits(production: str, finetuned: str, kept: str) -> None:
    box = OcrBox(production, 0.9, (0, 0, 10, 10))
    out = pick_digits(box, (finetuned, 0.4))
    assert (out.text, out.score, out.bbox) == ((finetuned, 0.4, box.bbox) if kept == "ft" else (production, 0.9,
                                                                                                 box.bbox))


def test_crop_box_clips_to_the_image_and_rejects_empty_boxes() -> None:
    image = np.zeros((40, 100, 3), dtype=np.uint8)
    crop = crop_box(image, (90.2, -5.0, 130.0, 20.5))
    assert crop is not None and crop.shape == (21, 10, 3)
    assert crop_box(image, (120.0, 0.0, 150.0, 10.0)) is None
    assert crop_box(image, (10.0, 10.0, 10.0, 20.0)) is None


# ---------------------------------------------------------------- cache OCR (D42)


def test_cache_key_changes_only_when_the_switch_is_on(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ocr_cache.CHIFFRES_FT_ENV == CHIFFRES_FT_ENV
    off = ocr_cache.version_code()
    assert off == ocr_cache.version_code(ocr_cache.CACHE_VERSION)  # inchangé par rapport à avant
    monkeypatch.setenv(CHIFFRES_FT_ENV, "1")
    assert ocr_cache.version_code() != off
