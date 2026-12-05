"""Mesure de la reconstruction des tableaux scannés (partie A, D119).

Lit chaque image (ou PDF rendu en image à 300 DPI, comme un scan) avec l'OCR de production,
puis reconstruit les tableaux avec reading/tableaux.py. Affiche des chiffres seulement.

Usage :
  python scripts/mesurer_tableaux_ocr.py fichier1.png [fichier2.pdf ...] [--colonnes] [--attendu attendu.json]

--colonnes : active DS3_OCR_COLONNES=1 (D118) pour couper les rangées en colonnes avant la reconstruction.
--option   : active DS3_OCR_TABLEAUX=1 et mesure les tableaux de page.tables, remplis par ocr.py.
--afficher : affiche chaque case (documents FICTIFS uniquement), pour écrire un --attendu.
--attendu  : JSON (documents FICTIFS) {"fichier.png": [[rangée, colonne, "texte"], ...]} ;
             compte les cases attendues retrouvées à la bonne place (texte None = case vide attendue).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import unicodedata
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))


def _norm(texte: str | None) -> str | None:
    if texte is None:
        return None
    return "".join(unicodedata.normalize("NFKC", texte).split()).lower()


def _image(chemin: Path, dossier: Path) -> Path:
    if chemin.suffix.lower() != ".pdf":
        return chemin
    import pymupdf

    sortie = dossier / (chemin.stem + ".png")
    with pymupdf.open(chemin) as doc:
        doc[0].get_pixmap(dpi=300).save(str(sortie))
    return sortie


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("fichiers", nargs="+")
    p.add_argument("--colonnes", action="store_true")
    p.add_argument("--option", action="store_true",
                   help="active DS3_OCR_TABLEAUX=1 et mesure page.tables rempli par ocr.py (D119)")
    p.add_argument("--attendu")
    p.add_argument("--afficher", action="store_true",
                   help="affiche chaque case (rangée, colonne, texte) : DOCUMENTS FICTIFS uniquement")
    args = p.parse_args()

    if args.colonnes:
        os.environ["DS3_OCR_COLONNES"] = "1"
    if args.option:
        os.environ["DS3_OCR_TABLEAUX"] = "1"
    from src.document_intelligence.reading.ocr import read_image
    from src.document_intelligence.reading.tableaux import detecter_tableaux

    attendus: dict[str, list[list[object]]] = {}
    if args.attendu:
        attendus = json.loads(Path(args.attendu).read_text(encoding="utf-8-sig"))

    total_att = total_ok = 0
    with tempfile.TemporaryDirectory() as tmp:
        for k, nom in enumerate(args.fichiers, start=1):
            chemin = Path(nom)
            doc = read_image(_image(chemin, Path(tmp)))
            if args.option:
                tables = [t for page in doc.pages for t in page.tables]
            else:
                tables = [t for page in doc.pages for t in detecter_tableaux(page)]
            print(f"document {k} : {len(tables)} tableau(x)")
            for t in tables:
                pleines = [c for c in t.cells if c.text is not None]
                conf = sum(c.confidence for c in pleines) / len(pleines) if pleines else 0.0
                print(f"  {t.table_id} : {t.n_rows} rangées × {t.n_cols} colonnes, "
                      f"{len(pleines)}/{len(t.cells)} cases remplies, confiance moyenne {conf:.3f}")
                if args.afficher:
                    for c in t.cells:
                        print(f"    [{c.row}, {c.col}] {c.text if c.text is not None else '(vide)'}")
            att = attendus.get(chemin.name, [])
            if att:
                cases = {(c.row, c.col): _norm(c.text) for t in tables[:1] for c in t.cells}
                ok = sum(1 for r, c, texte in att if cases.get((int(r), int(c)), "∅") == _norm(texte))
                total_att += len(att)
                total_ok += ok
                print(f"  cases attendues retrouvées à la bonne place : {ok}/{len(att)}")
    if total_att:
        print(f"TOTAL cases attendues : {total_ok}/{total_att}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
