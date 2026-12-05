"""Grilles de salaires fictives du jeu de référence DS3 (D114) : documents inventés, montants connus exactement.

- DS3-G01 : grille française en PDF natif (titre, secteur, date d'effet en toutes lettres, base légale, unité,
  ligne des anciennetés), 4 catégories x 6 échelons ;
- DS3-G02 : grille arabe en PDF natif, de droite à gauche (échelons 1 à 5 écrits de droite à gauche), 3 catégories ;
- DS3-G03 : grille française dont une case est vide (« - ») : aucun montant de cette catégorie n'est rendu ; ni date
  d'effet ni unité imprimées ;
- DS3-G04 : grille en XLSX (D113), 3 catégories x 4 échelons, date d'effet en date Excel ;
- DS3-G05 : la fiche de paie fictive 01 envoyée comme grille : refus NO_TABLE_FOUND.

Toutes les données sont inventées et chaque document porte la mention « DOCUMENT FICTIF ». Aucune valeur ne vient
d'une convention réelle.

Régénérer (depuis la racine du dépôt) :
    python -m src.document_intelligence.evaluation.fictive_grids
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

import pymupdf

from src.document_intelligence.evaluation.fictive_contracts import SOURCE_COLUMNS, TODAY
from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR, FICTIVE_MARK, GOLDEN_DIR, _font_css
from src.document_intelligence.evaluation.xlsx_writer import Cell, Sheet, write_xlsx

GRIDS_GOLDEN_FILE: Final = GOLDEN_DIR / "ds3_golden_grilles.v0.json"
GRIDS_SOURCES_FILE: Final = GOLDEN_DIR / "sources_grilles.csv"
PAYSLIP_01: Final = "paie_fictive_01_fr.pdf"


def _amounts(start: str, step: str, n: int) -> list[str | None]:
    return [f"{Decimal(start) + i * Decimal(step):.3f}" for i in range(n)]


def _printed(amount: str) -> str:
    """« 1275.000 » -> « 1 275,000 » (façon tunisienne)."""
    integer, decimals = amount.split(".")
    groups = f"{int(integer):,}".replace(",", " ")
    return f"{groups},{decimals}"


@dataclass
class FictiveGrid:
    doc_id: str
    case_id: str
    file_name: str
    lang: str
    categorie: str
    header_lines: list[str]  # lignes au-dessus du tableau
    grades: list[int]  # ordre d'écriture de la ligne des échelons
    seniority: list[str] | None  # dans l'ordre des échelons 1..n
    rows: dict[int, list[str | None]]  # catégorie -> montants attendus, échelons 1..n (None = case vide)
    expected: dict[str, Any]  # title, sector_ar, effective_date, unit, legal_basis (None = non imprimé)
    printed: dict[str, Any]  # texte imprimé de ces éléments, et repères des lignes du tableau
    note: str = ""
    row_label: str = "Catégorie {c}"
    grades_label: str = "Échelon"
    seniority_label: str = "Ancienneté"
    issue: str = "ok"
    extra: dict[str, Any] = field(default_factory=dict)


G01_ROWS: Final = {c: _amounts(str(380 + 40 * c), "8.400", 6) for c in range(1, 5)}
G02_ROWS: Final = {c: _amounts(str(500 + 60 * c), "12.250", 5) for c in range(1, 4)}
G03_ROWS: Final[dict[int, list[str | None]]] = {
    1: _amounts("455.000", "9.100", 5),
    2: [*_amounts("495.000", "9.900", 2), None, *_amounts("524.700", "9.900", 2)],
    3: _amounts("540.000", "10.800", 5),
}
G04_ROWS: Final = {c: _amounts(str(600 + 75 * c), "15.500", 4) for c in range(1, 4)}

GRIDS: Final[list[FictiveGrid]] = [
    FictiveGrid(
        doc_id="FICTIF-G01", case_id="DS3-G01", file_name="grille_fictive_g01_fr.pdf", lang="fr", categorie="ok",
        header_lines=["GRILLE DES SALAIRES N° 1", "Secteur : Industrie fictive du carton",
                      "Applicable à partir du 1er mai 2024",
                      "Base légale : Article 12 de la convention collective fictive",
                      "Montants en dinars par mois"],
        grades=[1, 2, 3, 4, 5, 6], seniority=["0-1", "1-3", "3-5", "5-7", "7-9", "9 +"],
        rows=dict(G01_ROWS),
        expected={"title": "GRILLE DES SALAIRES N° 1", "sector_ar": "Industrie fictive du carton",
                  "effective_date": "2024-05-01", "unit": "TND/mois",
                  "legal_basis": "Article 12 de la convention collective fictive"},
        printed={"title": "GRILLE DES SALAIRES N° 1", "sector": "Industrie fictive du carton",
                 "effective_date": "1er mai 2024", "legal_basis": "Article 12 de la convention collective fictive",
                 "unit": "dinars par mois"},
        note="Grille complète, PDF natif : 24 montants, anciennetés par échelon (« 9 + » sans durée).",
    ),
    FictiveGrid(
        doc_id="FICTIF-G02", case_id="DS3-G02", file_name="grille_fictive_g02_ar.pdf", lang="ar", categorie="ok",
        header_lines=["جدول الأجور عدد 3", "القطاع : قطاع الصناعات الوهمية",
                      "يقع العمل به بداية من 1 جانفي 2025", "السند القانوني : الفصل 21", "الأجر الشهري بالدينار"],
        grades=[1, 2, 3, 4, 5], seniority=None, rows=dict(G02_ROWS),
        row_label="الصنف {c}", grades_label="الدرجة",
        expected={"title": "جدول الأجور عدد 3", "sector_ar": "قطاع الصناعات الوهمية",
                  "effective_date": "2025-01-01", "unit": "TND/mois", "legal_basis": "الفصل 21"},
        printed={"title": "جدول الأجور عدد 3", "sector": "قطاع الصناعات الوهمية", "effective_date": "1 جانفي 2025",
                 "legal_basis": "الفصل 21", "unit": "الأجر الشهري"},
        note="Grille arabe, de droite à gauche : l'échelon 1 est à droite. Le code lit les échelons dans l'ordre de la "
        "ligne des échelons et les montants dans le même ordre : aucun montant n'est décalé.",
    ),
    FictiveGrid(
        doc_id="FICTIF-G03", case_id="DS3-G03", file_name="grille_fictive_g03_case_vide.pdf", lang="fr",
        categorie="piege", issue="partiel",
        header_lines=["GRILLE DES SALAIRES N° 2", "Secteur : Commerce fictif de détail"],
        grades=[1, 2, 3, 4, 5], seniority=None, rows=dict(G03_ROWS),
        expected={"title": "GRILLE DES SALAIRES N° 2", "sector_ar": "Commerce fictif de détail",
                  "effective_date": None, "unit": None, "legal_basis": None},
        printed={"title": "GRILLE DES SALAIRES N° 2", "sector": "Commerce fictif de détail"},
        note="Case vide (« - ») en catégorie 2, échelon 3 : les 4 autres montants ne sont pas rendus non plus, pour ne "
        "pas les décaler (valeur_incoherente). Ni date d'effet ni unité imprimées : null, rien n'est supposé.",
    ),
    FictiveGrid(
        doc_id="FICTIF-G04", case_id="DS3-G04", file_name="grille_fictive_g04.xlsx", lang="fr", categorie="ok",
        header_lines=[], grades=[1, 2, 3, 4], seniority=None, rows=dict(G04_ROWS),
        expected={"title": "Grille des salaires n° 4", "sector_ar": "Transport fictif de marchandises",
                  "effective_date": "2025-07-01", "unit": "TND/mois", "legal_basis": None},
        printed={"title": "Grille des salaires n° 4", "sector": "Transport fictif de marchandises",
                 "effective_date": "01/07/2025", "unit": "dinars par mois"},
        note="Grille en XLSX (D113) : une ligne par rangée, date d'effet en date Excel, montants au format « 0.000 ».",
    ),
    FictiveGrid(
        doc_id="FICTIF-01", case_id="DS3-G05", file_name=PAYSLIP_01, lang="fr", categorie="piege", issue="refus",
        header_lines=[], grades=[], seniority=None, rows={}, expected={}, printed={},
        note="Une fiche de paie envoyée pour en lire la grille : aucune grille, refus NO_TABLE_FOUND.",
    ),
]

# ------------------------------------------------------------------ écriture

LEFT, TOP, STEP = 40.0, 70.0, 22.0
COL0, COLW = 150.0, 62.0  # largeur de la colonne des libellés, puis des colonnes d'échelon


def _text(page: pymupdf.Page, x: float, y: float, text: str, arabic: bool, width: float = 140.0) -> None:
    if arabic and any("؀" <= ch <= "ۿ" for ch in text):
        css, archive = _font_css()
        page.insert_htmlbox(pymupdf.Rect(x, y - 19.5, x + width, y + 3), f'<p dir="rtl">{text}</p>', css=css,
                            archive=archive, scale_low=1)
    else:
        page.insert_text((x, y), text, fontsize=9)


def _table_row(page: pymupdf.Page, y: float, label: str, cells: list[str], arabic: bool) -> None:
    """Libellé puis une case par échelon ; en arabe, le libellé est à droite et les échelons vont vers la gauche."""
    width = page.rect.width
    if arabic:
        _text(page, width - LEFT - COL0, y, label, True, COL0)
        for k, cell in enumerate(cells):
            page.insert_text((width - LEFT - COL0 - (k + 1) * COLW, y), cell, fontsize=9)
    else:
        _text(page, LEFT, y, label, False)
        for k, cell in enumerate(cells):
            page.insert_text((LEFT + COL0 + k * COLW, y), cell, fontsize=9)


def write_grid_pdf(spec: FictiveGrid, out_dir: Path = DOCS_DIR) -> Path:
    arabic = spec.lang == "ar"
    pdf = pymupdf.open()
    page = pdf.new_page(width=842, height=595)  # A4 paysage
    page.insert_text((LEFT, 40), FICTIVE_MARK, fontsize=8, color=(0.6, 0.6, 0.6))
    y = TOP
    for text in spec.header_lines:
        _text(page, page.rect.width - LEFT - 400 if arabic else LEFT, y, text, arabic, 400)
        y += STEP
    y += STEP / 2
    _table_row(page, y, spec.grades_label, [str(g) for g in spec.grades], arabic)
    if spec.seniority:
        y += STEP
        _table_row(page, y, spec.seniority_label, spec.seniority, arabic)
    for category, amounts in spec.rows.items():
        y += STEP
        cells = [_printed(a) if a else "-" for a in amounts]
        _table_row(page, y, spec.row_label.format(c=category), cells, arabic)
    path = out_dir / spec.file_name
    pdf.subset_fonts()
    pdf.set_metadata({"title": spec.file_name, "creator": "9anoun AI - DS3 (document fictif)"})
    pdf.save(path, garbage=4, deflate=True)
    pdf.close()
    return path


def write_grid_xlsx(spec: FictiveGrid, out_dir: Path = DOCS_DIR) -> Path:
    rows: list[list[Any]] = [
        [FICTIVE_MARK], [spec.expected["title"]], ["Secteur", spec.expected["sector_ar"]],
        ["Date d'effet", date(2025, 7, 1)], ["Montants en dinars par mois"], [],
        ["Catégorie", *(f"Échelon {g}" for g in spec.grades)],
        *([spec.row_label.format(c=c), *(Cell(float(a), "amount") for a in amounts if a)]
          for c, amounts in spec.rows.items()),
    ]
    return write_xlsx([Sheet("Grille 4", rows)], out_dir / spec.file_name)


def write_grid(spec: FictiveGrid, out_dir: Path = DOCS_DIR) -> Path | None:
    if spec.file_name == PAYSLIP_01:
        return None  # document existant du jeu des fiches de paie
    return write_grid_xlsx(spec, out_dir) if spec.file_name.endswith(".xlsx") else write_grid_pdf(spec, out_dir)


# ------------------------------------------------------------------ jeu de référence


def golden_case(spec: FictiveGrid) -> dict[str, Any]:
    case: dict[str, Any] = {
        "id": spec.case_id, "categorie": spec.categorie, "certitude": "L", "decision": "D114",
        "verification_humaine": False, "doc_id": spec.doc_id,
        "requete": {"operation": "extract_wage_grid", "expected_type": None, "lang": spec.lang,
                    "file_name": spec.file_name},
    }
    if spec.issue == "refus":
        case["attendu"] = {"issue": "refus", "code_v2": "SOURCE_MANQUANTE", "ds3_code": "NO_TABLE_FOUND"}
        case["texte_imprime"] = {}
    else:
        by_grade = dict(zip(range(1, len(spec.grades) + 1), spec.seniority or [], strict=False))
        case["attendu"] = {
            "issue": spec.issue,
            "grid": {
                **spec.expected,
                "grades": [{"grade": g, "seniority": by_grade.get(g)} for g in sorted(spec.grades)],
                # une case vide : aucun montant de la catégorie n'est attendu (ils seraient décalés)
                "values": {str(c): amounts if all(amounts) else [None] * len(amounts)
                           for c, amounts in spec.rows.items()},
            },
        }
        case["texte_imprime"] = {
            **spec.printed,
            "grades_line": spec.grades_label if spec.header_lines else "Catégorie  Échelon 1",
            "seniority_line": spec.seniority_label if spec.seniority else None,
            "rows": {str(c): spec.row_label.format(c=c) for c in spec.rows},
        }
    case["note"] = spec.note
    return case


def build_grids_golden() -> dict[str, Any]:
    return {
        "version": "ds3_golden_grilles.v0",
        "description": "Jeu de référence DS3 des grilles de salaires en live (D114). Documents fictifs générés par "
        "fictive_grids.py : grille française, grille arabe de droite à gauche, case vide, XLSX, et une fiche de paie "
        "sans grille (refus).",
        "conventions": {
            "values": "catégorie -> montants des échelons 1..n (null = montant non rendu, valeur_incoherente)",
            "grid": "titre, secteur, date d'effet (AAAA-MM-JJ), unité (TND/mois…), base légale ; null = non imprimé",
            "texte_imprime": "texte tel qu'il est imprimé, et repères des lignes du tableau",
        },
        "cases": [golden_case(spec) for spec in GRIDS],
    }


def write_grid_sources(path: Path = GRIDS_SOURCES_FILE) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as f:
        writer = csv.DictWriter(f, fieldnames=SOURCE_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for spec in GRIDS:
            if spec.file_name == PAYSLIP_01:
                continue  # déjà inscrite dans sources_documents.csv
            writer.writerow({
                "doc_id": spec.doc_id, "fichier": spec.file_name, "type_document": "convention_collective",
                "langue": spec.lang, "format": "xlsx" if spec.file_name.endswith(".xlsx") else "pdf_natif",
                "source": "fictif", "url": "", "licence": "création de l'équipe", "date_telechargement": TODAY,
                "donnees_personnelles": "non", "anonymise": "na",
                "stockage": "src/document_intelligence/evaluation/golden_sets/documents/", "collecte_par": "Hadil",
                "remarques": "généré par fictive_grids.py",
            })


def main() -> None:
    for spec in GRIDS:
        if (path := write_grid(spec)) is not None:
            print(f"écrit : {path.name}")
    GRIDS_GOLDEN_FILE.write_text(json.dumps(build_grids_golden(), ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
    write_grid_sources()
    print(f"{len(GRIDS)} cas écrits dans {GRIDS_GOLDEN_FILE.name} et {GRIDS_SOURCES_FILE.name}")


if __name__ == "__main__":
    main()
