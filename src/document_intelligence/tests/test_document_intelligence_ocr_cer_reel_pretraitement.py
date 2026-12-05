"""Option --pretraitement de scripts/evaluer_cer_reel.py (D117) : fichier de résultats à part, sortie d'origine inchangée.

Données fictives, sans modèle (--sans-modeles) : aucun Paddle n'est chargé.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "evaluer_cer_reel.py"


def _evaluer() -> ModuleType:
    spec = importlib.util.spec_from_file_location("evaluer_cer_reel_pretraitement_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _annotation(folder: Path) -> Path:
    folder.mkdir(parents=True)
    csv_path = folder / "annotation.csv"
    csv_path.write_text("id;image;texte_correct\n0001;ligne_0001.png;Salaire de base 500,000\n"
                        "0002;ligne_0002.png;Prime 56,000\n", encoding="utf-8")
    lectures = {"format": "ds3.lectures_ocr.v1", "lectures": {"0001": "Salaire de base 500,000", "0002": "Prime 56,0"}}
    (folder / "lectures_ocr.json").write_text(json.dumps(lectures), encoding="utf-8")
    return csv_path


def test_pretraitement_fichier_a_part_et_cle(tmp_path: Path) -> None:
    evaluer = _evaluer()
    csv_path = _annotation(tmp_path / "lot")
    assert evaluer.main([str(csv_path), "--sans-modeles", "--pretraitement"]) == 0
    assert not (csv_path.parent / evaluer.RESULTS_NAME).exists()
    saved = json.loads((csv_path.parent / "resultats_cer_reel_pretraitement.json").read_text(encoding="utf-8"))
    assert saved["parametres"]["pretraitement"] is True


def test_sans_option_fichier_d_origine_inchange(tmp_path: Path) -> None:
    evaluer = _evaluer()
    csv_path = _annotation(tmp_path / "lot")
    assert evaluer.main([str(csv_path), "--sans-modeles"]) == 0
    origine = csv_path.parent / "resultats_cer_reel.json"
    avant = origine.read_bytes()
    assert "pretraitement" not in json.loads(avant)["parametres"]
    assert evaluer.main([str(csv_path), "--sans-modeles", "--pretraitement"]) == 0
    assert origine.read_bytes() == avant  # le run avec l'option n'écrase pas les résultats d'origine
    assert evaluer.main([str(csv_path), "--sans-modeles"]) == 0
    assert origine.read_bytes() == avant  # sans l'option : même fichier qu'avant
