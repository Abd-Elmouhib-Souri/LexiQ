"""Script de mesure du temps de l'OCR : fonctionne sans PaddleOCR avec un faux moteur (aucun texte de document)."""

from __future__ import annotations

import json
from typing import Any

import pytest

pytest.importorskip("PIL")
pytest.importorskip("numpy")

from src.document_intelligence.evaluation.fictive_documents import GOLDEN_FILE
from src.document_intelligence.evaluation.profil_ocr import REGLAGES, mesurer
from src.document_intelligence.reading.ocr import OcrBox


class _FakeEngine:
    name = "faux"

    def __init__(self, det_limit_side_len: int | None = None) -> None:
        self.det_limit_side_len = det_limit_side_len

    def _pipeline(self, lang: str) -> None:
        return None

    def recognize(self, image: Any, lang: str) -> list[OcrBox]:
        return [OcrBox(text="Leila Hamdi", score=0.99, bbox=(10, 10, 200, 40))]


@pytest.mark.parametrize("nom", ["actuel", "langue_connue", "detecteur_2000"])
def test_profile_measures_each_scan_without_crashing(nom: str) -> None:
    cases = {c["id"]: c for c in json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))["cases"]}
    results = mesurer(REGLAGES[nom], cases, factory=_FakeEngine)
    assert [r["cas"] for r in results] == ["DS3-03", "DS3-10"]
    assert all(r["erreur"] is None and r["statut"] == "ok" and r["lectures"] for r in results)
    fr = results[1]
    assert fr["valeurs_retrouvees"].startswith("1/")  # « Leila Hamdi » retrouvé
    if nom == "langue_connue":
        assert [lang for lang, _ in fr["lectures"]] == ["fr"]  # pas de double lecture



# ------------------------------------------------------------ revue DS4 de la PR #127

def _cases() -> dict[str, Any]:
    return {c["id"]: c for c in json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))["cases"]}


class _BrokenLoading(_FakeEngine):
    def _pipeline(self, lang: str) -> None:
        raise RuntimeError("modèle introuvable : Salaire fictif 641,013")


class _BrokenReading(_FakeEngine):
    def recognize(self, image: Any, lang: str) -> list[OcrBox]:
        raise RuntimeError("lecture impossible : Salaire fictif 641,013")


def test_model_loading_failure_is_reported_and_does_not_stop_the_other_settings() -> None:
    results = mesurer(REGLAGES["actuel"], _cases(), factory=_BrokenLoading)  # ne lève pas
    assert [r["statut"] for r in results] == ["echec_chargement", "echec_chargement"]
    assert all(r["erreur"] == "chargement des modèles : RuntimeError" and r["valeurs_retrouvees"] is None
               for r in results)
    assert "641" not in json.dumps(results)  # aucun texte de document dans le bilan
    after = mesurer(REGLAGES["langue_connue"], _cases(), factory=_FakeEngine)  # les réglages suivants continuent
    assert [r["statut"] for r in after] == ["ok", "ok"]


def test_total_ocr_failure_is_never_reported_as_a_valid_measure() -> None:
    results = mesurer(REGLAGES["actuel"], _cases(), factory=_BrokenReading)
    assert all(r["statut"] == "echec_total" and r["lectures"] == [] and r["lectures_en_echec"] >= 1 for r in results)
    assert all(r["erreur"].startswith("toutes les lectures OCR ont échoué (RuntimeError)") for r in results)
    assert "641" not in json.dumps(results)


def test_partial_ocr_failure_is_reported() -> None:
    """DS3-10 (français) est lu en arabe puis en latin : la lecture latine échoue, la lecture arabe a réussi."""
    class _LatinFails(_FakeEngine):
        def recognize(self, image: Any, lang: str) -> list[OcrBox]:
            if lang == "fr":
                raise RuntimeError("lecture latine impossible")
            return [OcrBox(text="ligne", score=0.5, bbox=(10, 10, 200, 40))]

    results = {r["cas"]: r for r in mesurer(REGLAGES["actuel"], _cases(), factory=_LatinFails)}
    fr = results["DS3-10"]
    assert fr["statut"] == "echec_partiel" and fr["lectures_en_echec"] >= 1 and fr["lectures"]
    assert fr["erreur"].endswith("lecture(s) OCR en échec (RuntimeError)")
