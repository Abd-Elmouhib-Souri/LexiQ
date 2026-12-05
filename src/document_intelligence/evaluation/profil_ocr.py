r"""Mesure du temps de l'OCR (partie A) sur les scans fictifs, réglage par réglage (mesure qui a décidé D116).

Pour chaque scan fictif (DS3-03 arabe, DS3-10 français) et chaque réglage, mesure :
- le temps de chargement des modèles (une fois par réglage, hors mesure) ;
- le temps de l'OCR du document, et le nombre de lectures du modèle (2 = double lecture « auto » : arabe puis latin) ;
- combien des valeurs imprimées du jeu de référence se retrouvent dans le texte lu (qualité utile pour l'extraction).

Réglages comparés :
- actuel : le réglage d'avant D116 (D103) : 300 DPI, image entière donnée au détecteur, langue « auto » ;
- langue connue : même chose, mais la langue du document est donnée (pas de double lecture) ;
- détecteur limité à 2000 px ou 1600 px (côté le plus long) ; 1600 px est le réglage par défaut depuis D116 ;
- rendu à 200 DPI.

Lancer depuis la racine du dépôt (PaddleOCR installé, aucun réseau, aucun Gemini, documents fictifs seulement) :
    python -m src.document_intelligence.evaluation.profil_ocr
    python -m src.document_intelligence.evaluation.profil_ocr --reglages actuel langue_connue
Le résumé est écrit dans evaluation/bilans/profil_ocr_<AAAAMMJJ_HHMMSS>.json (aucun texte de document).
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR, GOLDEN_FILE
from src.document_intelligence.extraction.verify import contains_value
from src.document_intelligence.reading.ocr import (
    OcrBox,
    OcrLang,
    PaddleEngine,
    ocr_pending_zones,
)
from src.document_intelligence.reading.pdf_natif import read_pdf

BILANS_DIR: Final = Path(__file__).resolve().parent / "bilans"
SCANS: Final[dict[str, OcrLang]] = {"DS3-03": "ar", "DS3-10": "fr"}


@dataclass(frozen=True)
class Reglage:
    nom: str
    dpi: int = 300
    det_limit: int | None = None  # None = image entière (réglage D103, avant D116)
    langue_connue: bool = False


REGLAGES: Final = {
    r.nom: r for r in (
        Reglage("actuel"),
        Reglage("langue_connue", langue_connue=True),
        Reglage("detecteur_2000", det_limit=2000),
        Reglage("detecteur_1600", det_limit=1600),
        Reglage("dpi_200", dpi=200),
    )
}


class _Chrono:
    """Moteur qui compte et chronomètre les lectures du vrai moteur."""

    def __init__(self, engine: PaddleEngine) -> None:
        self.engine = engine
        self.name = engine.name
        self.lectures: list[tuple[str, float]] = []
        self.echecs: list[str] = []  # type d'erreur de chaque lecture en échec, jamais son message (revue DS4)

    def recognize(self, image: Any, lang: OcrLang) -> list[OcrBox]:
        started = time.perf_counter()
        try:
            boxes = self.engine.recognize(image, lang)
        except Exception as exc:
            self.echecs.append(type(exc).__name__)
            raise
        self.lectures.append((lang, round(time.perf_counter() - started, 2)))
        return boxes


def mesurer(reglage: Reglage, cases: dict[str, Any], factory: Any = PaddleEngine) -> list[dict[str, Any]]:
    """Mesure un réglage sur les deux scans. Revue DS4 de la PR #127 : un échec de chargement des modèles ne
    s'échappe pas, il est noté pour ce réglage (« statut » = « echec_chargement ») et les autres réglages continuent ;
    une lecture OCR en échec est comptée, et le statut dit « echec_total » ou « echec_partiel », pour ne jamais
    confondre une panne avec une mesure qui ne retrouve aucune valeur. Les erreurs ne gardent que leur type."""
    started = time.perf_counter()
    try:
        engine = factory(det_limit_side_len=reglage.det_limit)
        for lang in ("ar", "fr"):
            engine._pipeline(lang)  # chargement des modèles, hors mesure
    except Exception as exc:  # noqa: BLE001 - un réglage qui ne charge pas ne doit pas arrêter les autres
        erreur: str | None = f"chargement des modèles : {type(exc).__name__}"
        print(f"{reglage.nom:16} ERREUR {erreur}")
        return [{"reglage": reglage.nom, "cas": case_id, "langue": langue, "chargement_s": None, "ocr_s": None,
                 "lectures": [], "lectures_en_echec": 0, "valeurs_retrouvees": None, "statut": "echec_chargement",
                 "erreur": erreur} for case_id, langue in SCANS.items()]
    chargement = round(time.perf_counter() - started, 1)
    resultats = []
    for case_id, langue in SCANS.items():
        case = cases[case_id]
        path = DOCS_DIR / case["requete"]["file_name"]
        chrono = _Chrono(engine)
        started = time.perf_counter()
        try:
            doc = ocr_pending_zones(read_pdf(path), path, engine=chrono, dpi=reglage.dpi,
                                    lang=langue if reglage.langue_connue else "auto")
            erreur = None
        except Exception as exc:  # noqa: BLE001 - un réglage refusé par PaddleOCR ne doit pas arrêter la mesure
            doc, erreur = None, type(exc).__name__
        duree = round(time.perf_counter() - started, 1)
        texte = "\n".join(line.text for page in doc.pages for line in page.lines) if doc else ""
        valeurs = [v for v in case["texte_imprime"].values() if v]
        trouvees = sum(1 for v in valeurs if any(contains_value(line, v) for line in texte.splitlines()))
        if doc is None:
            statut = "echec_total"
        elif chrono.echecs and not chrono.lectures:
            statut, erreur = "echec_total", f"toutes les lectures OCR ont échoué ({', '.join(sorted(set(chrono.echecs)))})"
        elif chrono.echecs:
            statut, erreur = "echec_partiel", (f"{len(chrono.echecs)} lecture(s) OCR en échec "
                                               f"({', '.join(sorted(set(chrono.echecs)))})")
        else:
            statut = "ok"
        resultats.append({"reglage": reglage.nom, "cas": case_id, "langue": langue, "chargement_s": chargement,
                          "ocr_s": duree, "lectures": chrono.lectures, "lectures_en_echec": len(chrono.echecs),
                          "valeurs_retrouvees": f"{trouvees}/{len(valeurs)}", "statut": statut, "erreur": erreur})
        print(f"{reglage.nom:16} {case_id}  OCR {duree:6.1f} s  lectures {chrono.lectures}  "
              f"valeurs retrouvées {trouvees}/{len(valeurs)}  {statut}" + (f"  ERREUR {erreur}" if erreur else ""))
    return resultats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mesure le temps de l'OCR sur les scans fictifs.")
    parser.add_argument("--reglages", nargs="*", choices=sorted(REGLAGES), help="Réglages (par défaut : tous).")
    args = parser.parse_args(argv)
    cases = {c["id"]: c for c in json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))["cases"]}
    resultats = [r for nom in (args.reglages or list(REGLAGES)) for r in mesurer(REGLAGES[nom], cases)]
    BILANS_DIR.mkdir(exist_ok=True)
    out = BILANS_DIR / f"profil_ocr_{time.strftime('%Y%m%d_%H%M%S')}.json"
    out.write_text(json.dumps({"evaluation": "profil_ocr", "date": time.strftime("%Y-%m-%d"), "resultats": resultats},
                              ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Résumé (sans texte de document) : {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
