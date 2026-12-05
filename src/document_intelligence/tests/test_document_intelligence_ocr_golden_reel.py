"""Vrai PaddleOCR sur les fiches scannées du jeu de référence (DS3-03 en arabe, DS3-10 en français).

Données FICTIVES uniquement (documents du jeu de référence). Aucun appel à Gemini ni au réseau : seule la
lecture (texte natif puis OCR des zones en attente, `read_document`) est exercée.

Pour chaque fiche, on vérifie que :
- aucune zone n'est restée en attente ;
- les lignes lues par l'OCR ont `source = "ocr"` et une confiance entre 0 et 1 ;
- chaque valeur imprimée attendue (`texte_imprime`, libellés et montants des lignes de paie) figure **en
  entier** dans au moins une ligne OCR, avec la même règle que la vérification DS3 (`contains_value`, D32).

Ignoré si PaddleOCR (requirements-ocr.txt), numpy ou PIL ne sont pas installés. Lent : environ une demi-minute
par fiche sur CPU, plus le chargement des modèles.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("paddleocr")
pytest.importorskip("numpy")
pytest.importorskip("PIL")

from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR, GOLDEN_FILE  # noqa: E402
from src.document_intelligence.extraction.verify import contains_value  # noqa: E402
from src.document_intelligence.reading.ocr import chiffres_ft_enabled, read_document  # noqa: E402
from src.document_intelligence.tests.test_document_intelligence_golden import NEEDS_OCR  # noqa: E402

GOLDEN: dict[str, Any] = json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))
CASES = {case["id"]: case for case in GOLDEN["cases"]}


def _printed_amount(amount: str) -> str:
    """Montant normalisé du jeu de référence (« 56.000 ») -> forme imprimée sur la fiche (« 56,000 »)."""
    whole, _, millimes = amount.partition(".")
    return f"{whole},{millimes}" if millimes else whole


def _expected_values(case: dict[str, Any]) -> dict[str, str]:
    expected = {name: printed for name, printed in case["texte_imprime"].items() if printed is not None}
    for i, line in enumerate(case["attendu"].get("pay_lines", [])):
        expected[f"pay_lines[{i}].label"] = line["label"]
        expected[f"pay_lines[{i}].amount"] = _printed_amount(line["amount"])
    return expected


def test_needs_ocr_cases_exist() -> None:
    assert NEEDS_OCR and NEEDS_OCR <= set(CASES)


KNOWN_OCR_DEFECTS = {
    "DS3-03": "chiffres perdus dans les lignes arabes (période, date d'embauche, catégorie, échelon, horaire) ; "
              "montants en colonne bien lus",
}


def _case_param(case_id: str) -> Any:
    # DS3_OCR_CHIFFRES_FT=1 : les chiffres des lignes arabes sont relus par le modèle fine-tuné, DS3-03 doit passer
    reason = None if chiffres_ft_enabled() else KNOWN_OCR_DEFECTS.get(case_id)
    marks = [pytest.mark.xfail(strict=True, reason=reason)] if reason else []
    return pytest.param(case_id, marks=marks, id=case_id)


@pytest.mark.parametrize("case_id", [_case_param(case_id) for case_id in sorted(NEEDS_OCR)])
def test_real_ocr_reads_every_expected_value(case_id: str) -> None:
    case = CASES[case_id]
    path: Path = DOCS_DIR / case["requete"]["file_name"]

    start = time.perf_counter()
    doc = read_document(path)
    elapsed = time.perf_counter() - start
    print(f"\n{case_id} : lecture OCR en {elapsed:.1f} s")

    assert [z.zone_id for p in doc.pages for z in p.pending_zones] == [], doc.warnings
    ocr_lines = [line for page in doc.pages for line in page.lines if line.source == "ocr"]
    assert ocr_lines, doc.warnings
    for line in ocr_lines:
        assert 0.0 <= line.confidence <= 1.0, line.line_id

    missing = {
        name: printed
        for name, printed in _expected_values(case).items()
        if not any(contains_value(line.text, printed) for line in ocr_lines)
    }
    assert missing == {}, f"{case_id} : valeurs absentes des lignes OCR : {missing}"
