"""Fiches de paie fictives en XLSX et en CSV (D113) : documents inventés, réponses connues exactement.

- DS3-X01 : fiche de paie en XLSX, comme l'exporte un tableur : date d'embauche en date Excel, montants au format
  « #,##0.000 », brut, CNSS et net calculés par des formules (valeur enregistrée), une feuille masquée et une rangée
  masquée qui portent un ancien salaire (600) : pièges, ils ne doivent pas être lus.
- DS3-X02 : fiche de paie en CSV, comme l'exporte un logiciel de paie : séparateur « ; », virgule décimale, encodage
  Windows-1256 (libellés arabes et français), un tableau de rubriques (base, taux, montant).

Mêmes champs et même jeu de règles que les fiches de paie PDF (fiche_de_paie) ; toutes les données sont inventées et
chaque document porte la mention « DOCUMENT FICTIF ».

Régénérer (depuis la racine du dépôt) :
    python -m src.document_intelligence.evaluation.fictive_tableurs
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, Final

from src.document_intelligence.evaluation.fictive_contracts import (
    FictiveContract,
    _v,
    golden_case,
    write_contract_sources,
)
from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR, FICTIVE_MARK, GOLDEN_DIR
from src.document_intelligence.evaluation.xlsx_writer import Cell, Sheet, write_xlsx

TABLEURS_GOLDEN_FILE: Final = GOLDEN_DIR / "ds3_golden_tableurs.v0.json"
TABLEURS_SOURCES_FILE: Final = GOLDEN_DIR / "sources_tableurs.csv"

X01_SHEETS: Final = [
    Sheet("Paie mars 2026", [
        [FICTIVE_MARK],
        ["FICHE DE PAIE"],
        ["Employeur", "Atlas Services SARL (fictive)"],
        ["Salarié", "Ahmed Ben Salah"],
        ["Période", "Mars 2026"],
        ["Date d'embauche", date(2019, 9, 1)],
        ["Ancienneté", "6 ans 6 mois"],
        ["Catégorie", Cell(3), "Échelon", Cell(2)],
        ["Qualification", "Agent administratif"],
        ["Statut", "Permanent"],
        ["Mode de paiement", "Mensuel"],
        ["Horaire", "42 h/semaine"],
        [],
        ["Rubrique", "Montant"],
        ["Salaire de base", Cell(641.013, "amount")],
        ["Prime de transport", Cell(56, "amount")],
        ["Salaire brut", Cell(697.013, "amount", "B15+B16")],
        ["Retenue CNSS (9,18 %)", Cell(63.98579340000001, "amount", "B17*0.0918")],
        ["Net à payer", Cell(633.0272066, "amount", "B17-B18")],
        ["Salaire de base (ancien)", Cell(600, "amount")],
    ], hidden_rows={20}),
    Sheet("Brouillon", [["Salaire de base", Cell(600, "amount")], ["Catégorie", 1]], hidden=True),
]

X02_ROWS: Final = [
    [FICTIVE_MARK],
    ["Bulletin de paie", "Février 2026"],
    ["Matricule", "Nom", "Qualification"],
    ["0042", "Leila Hamdi", "Magasinière"],
    ["Date d'entrée", "03/05/2021"],
    ["Ancienneté", "4 ans 9 mois"],
    ["الصنف / Catégorie", "2", "الدرجة / Echelon", "3"],  # Windows-1256 n'a pas « É »
    ["Statut", "Temporaire"],
    ["Mode", "Mensuel"],
    ["Horaire", "208 h"],
    ["Rubrique", "Base", "Taux", "Montant"],
    ["الأجر الأساسي / Salaire de base", "", "", "520,300"],
    ["Prime de transport", "", "", "56,000"],
    ["Salaire brut", "", "", "576,300"],
    ["CNSS", "576,300", "9,18 %", "52,904"],
    ["Net à payer", "", "", "523,396"],
]

TABLEURS: Final[list[FictiveContract]] = [
    FictiveContract(
        doc_id="FICTIF-X01", case_id="DS3-X01", file_name="paie_fictive_x01.xlsx", lang="fr", categorie="piege",
        title="FICHE DE PAIE", lines=[],
        fields={
            "employee_name": _v("Ahmed Ben Salah"),
            "period_start": _v("Mars 2026", "2026-03-01"),
            "period_end": _v("Mars 2026", "2026-03-31"),
            "hire_date": _v("01/09/2019", "2019-09-01"),
            "seniority_years_printed": _v("6 ans 6 mois"),
            "category": _v("3"),
            "grade": _v("2"),
            "job_qualification": _v("Agent administratif"),
            "employment_status": _v("Permanent", "permanent"),
            "pay_mode": _v("Mensuel", "mensuel"),
            "work_hours_regime": _v("42 h/semaine", "42"),
            "base_salary": _v("641.013"),
            "gross_salary": _v("697.013"),
            "cnss_employee": _v("63.986"),
        },
        pay_lines=[("Prime de transport", "56.000")],
        emplacement="feuille « Paie mars 2026 », une ligne par rangée (numéro de ligne = numéro de rangée)",
        note="Fiche de paie en XLSX (D113) : date d'embauche en date Excel (lue 01/09/2019), montants au format "
        "« #,##0.000 », brut, CNSS et net donnés par des formules (valeur enregistrée ; la CNSS 63,9857934 est "
        "affichée 63.986). Pièges : la feuille masquée « Brouillon » et la rangée masquée 20 portent un ancien salaire "
        "(600) : jamais lus.",
    ),
    FictiveContract(
        doc_id="FICTIF-X02", case_id="DS3-X02", file_name="paie_fictive_x02.csv", lang="fr", categorie="ok",
        title="Bulletin de paie", lines=[],
        fields={
            "employee_name": _v("Leila Hamdi"),
            "period_start": _v("Février 2026", "2026-02-01"),
            "period_end": _v("Février 2026", "2026-02-28"),
            "hire_date": _v("03/05/2021", "2021-05-03"),
            "seniority_years_printed": _v("4 ans 9 mois"),
            "category": _v("2"),
            "grade": _v("3"),
            "job_qualification": _v("Magasinière"),
            "employment_status": _v("Temporaire", "temporaire"),
            "pay_mode": _v("Mensuel", "mensuel"),
            "work_hours_regime": _v("208 h", "48"),
            "base_salary": _v("520,300", "520.300"),
            "gross_salary": _v("576,300", "576.300"),
            "cnss_employee": _v("52,904", "52.904"),
        },
        pay_lines=[("Prime de transport", "56.000")],
        emplacement="une ligne par rangée du CSV (numéro de ligne = numéro de rangée)",
        note="Fiche de paie en CSV (D113), export d'un logiciel de paie : séparateur « ; », virgule décimale, encodage "
        "Windows-1256 (libellés arabes et français). La ligne CNSS porte aussi la base (576,300) et le taux : la "
        "retenue est le dernier montant.",
    ),
]


def write_tableur(spec: FictiveContract, out_dir: Path = DOCS_DIR) -> Path:
    path = out_dir / spec.file_name
    if spec.case_id == "DS3-X01":
        return write_xlsx(X01_SHEETS, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(";".join(f'"{c}"' if ";" in c else c for c in row) + "\r\n" for row in X02_ROWS)
    path.write_bytes(text.encode("cp1256"))
    return path


def build_tableurs_golden() -> dict[str, Any]:
    return {
        "version": "ds3_golden_tableurs.v0",
        "description": "Jeu de référence DS3 des fiches de paie en tableur (D113). Documents fictifs générés par "
        "fictive_tableurs.py : un XLSX (dates Excel, formats de montant, formules, feuille et rangée masquées) et un "
        "CSV (point-virgule, virgule décimale, Windows-1256).",
        "conventions": {
            "fields": "valeurs attendues dans la réponse ds3.v2 ; un champ non listé est attendu absent "
            "(null, absent_du_document)",
            "texte_imprime": "texte tel que le lecteur le rend (ce qu'Excel affiche, ou la case du CSV) : ce que "
            "Gemini doit recopier",
            "montant": "chaîne à 3 décimales, ex. \"641.013\"",
            "date": "AAAA-MM-JJ",
        },
        "cases": [golden_case(spec, "fiche_de_paie", "D113") for spec in TABLEURS],
    }


def main() -> None:
    for spec in TABLEURS:
        print(f"écrit : {write_tableur(spec).name}")
    TABLEURS_GOLDEN_FILE.write_text(
        json.dumps(build_tableurs_golden(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_contract_sources(TABLEURS_SOURCES_FILE, TABLEURS, "fiche_de_paie", "fictive_tableurs.py")
    print(f"{len(TABLEURS)} cas écrits dans {TABLEURS_GOLDEN_FILE.name} et {TABLEURS_SOURCES_FILE.name}")


if __name__ == "__main__":
    main()
