"""Contrats de travail fictifs du jeu de référence DS3 (D44) : documents inventés, réponses connues exactement.

Les cas suivent la demande de DS4 (Ghofrane) : un CDI explicite, un CDD explicite, un type absent (avec une date de
fin, dont on ne déduit rien), une contradiction salariale avec la fiche 01, une divergence d'horaire avec la fiche 01
et une citation manquante (salaire renvoyé à la grille, sans montant imprimé). Plus un contrat en arabe, et un
contrat en DOCX (D45 : en-tête, tableau, saut de page, ancien salaire supprimé en suivi des modifications).

Toutes les données sont inventées et chaque document porte la mention « DOCUMENT FICTIF ».

Régénérer (depuis la racine du dépôt) :
    python -m src.document_intelligence.evaluation.fictive_contracts
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

import pymupdf

from src.document_intelligence.evaluation.docx_writer import (
    PAGE,
    Deleted,
    DocxSpec,
    Inserted,
    P,
    Table,
    row,
    write_docx,
)
from src.document_intelligence.evaluation.fictive_documents import (
    DOCS_DIR,
    FICTIVE_MARK,
    GOLDEN_DIR,
    Value,
    _font_css,
)

CONTRACTS_GOLDEN_FILE: Final = GOLDEN_DIR / "ds3_golden_contrats.v0.json"
CONTRACTS_SOURCES_FILE: Final = GOLDEN_DIR / "sources_contrats.csv"
TODAY: Final = "2026-11-30"
LEFT, TOP, STEP, WIDTH = 60.0, 110.0, 21.0, 480.0


@dataclass
class FictiveContract:
    doc_id: str
    case_id: str
    file_name: str
    lang: str
    categorie: str  # ok | partiel | piege
    title: str
    lines: list[str]  # une ligne imprimée par entrée ; "" = ligne vide
    fields: dict[str, Value]  # champs du contrat (CONTRACT_FIELDS) ; un champ non listé est attendu absent
    pay_lines: list[tuple[str, str | None]] = field(default_factory=list)  # (libellé, montant attendu ou None)
    note: str = ""
    docx: DocxSpec | None = None  # D45 : contenu du DOCX (alors `lines` est vide)
    emplacement: str | None = None  # où lire les valeurs, pour le relecteur (par défaut : selon le format)


def _v(printed: str, expected: str | None = None, reason: str | None = None) -> Value:
    return Value(printed, printed if expected is None and reason is None else expected, reason)


CONTRACTS: Final[list[FictiveContract]] = [
    FictiveContract(
        doc_id="FICTIF-C01", case_id="DS3-C01", file_name="contrat_fictif_01_cdi.pdf", lang="fr", categorie="partiel",
        title="CONTRAT DE TRAVAIL",
        lines=[
            "Employeur : Atlas Services SARL (fictive)",
            "Salarié : Ahmed Ben Salah",
            "Type de contrat : Contrat à durée indéterminée",
            "Date d'entrée en fonction : 01/09/2019",
            "Période d'essai : 6 mois",
            "Emploi : Agent administratif",
            "Catégorie : 3   Échelon : 2",
            "Salaire de base : 641,013 dinars, payé mensuel",
            "Prime de transport : 56,000",
            "Durée du travail : 42 h/semaine",
            "Convention collective : Convention collective de la construction métallique",
            "",
            "Fait à Tunis, le 26/08/2019",
        ],
        fields={
            "employee_name": _v("Ahmed Ben Salah"),
            "employer_name": _v("Atlas Services SARL (fictive)"),
            "contract_type": _v("Contrat à durée indéterminée", "CDI"),
            "start_date": _v("01/09/2019", "2019-09-01"),
            "signature_date": _v("26/08/2019", "2019-08-26"),
            "trial_period": _v("6 mois"),
            "job_qualification": _v("Agent administratif"),
            "category": _v("3"),
            "grade": _v("2"),
            "base_salary": _v("641,013", "641.013"),
            "salary_unit": _v("mensuel"),
            "work_hours_regime": _v("42 h/semaine", "42"),
            "collective_agreement": _v("Convention collective de la construction métallique"),
        },
        pay_lines=[("Prime de transport", None)],
        note="CDI explicite, cohérent avec la fiche 01 (même salarié, même salaire, même horaire). "
        "Le secteur n'est pas imprimé : sector attendu absent, jamais déduit de la convention. "
        "La prime de transport est imprimée sans devise : montant attendu null, citation gardée (revues DS1 et DS4, "
        "PR #120).",
    ),
    FictiveContract(
        doc_id="FICTIF-C02", case_id="DS3-C02", file_name="contrat_fictif_02_cdd.pdf", lang="fr", categorie="partiel",
        title="CONTRAT DE TRAVAIL À DURÉE DÉTERMINÉE",
        lines=[
            "Entre la société Sahel Logistique (fictive), ci-après l'employeur,",
            "et Mme Leila Hamdi, ci-après la salariée.",
            "Nature du contrat : CDD",
            "Début : 01/02/2026",
            "Fin : 31/07/2026",
            "Poste : Magasinière",
            "Catégorie : 2   Échelon : 3",
            "Rémunération : 520,300 par mois",
            "Horaire : 48 heures par semaine",
            "Secteur : Commerce de distribution",
            "",
            "Fait à Sousse, le 28/01/2026",
        ],
        fields={
            "employee_name": _v("Leila Hamdi"),
            "employer_name": _v("Sahel Logistique (fictive)"),
            "contract_type": _v("CDD"),
            "start_date": _v("01/02/2026", "2026-02-01"),
            "end_date": _v("31/07/2026", "2026-07-31"),
            "signature_date": _v("28/01/2026", "2026-01-28"),
            "job_qualification": _v("Magasinière"),
            "category": _v("2"),
            "grade": _v("3"),
            "base_salary": _v("520,300", reason="valeur_incoherente"),  # aucune devise imprimée
            "salary_unit": _v("par mois", "mensuel"),
            "work_hours_regime": _v("48 heures par semaine", "48"),
            "sector": _v("Commerce de distribution"),
        },
        note="CDD explicite avec date de fin. Le titre imprime aussi « à durée déterminée » : la valeur attendue "
        "vient de la ligne « Nature du contrat ». « Rémunération : 520,300 par mois » n'imprime aucune devise : "
        "base_salary attendu null (valeur_incoherente), citation gardée (revues DS1 et DS4, PR #120).",
    ),
    FictiveContract(
        doc_id="FICTIF-C03", case_id="DS3-C03", file_name="contrat_fictif_03_type_absent.pdf", lang="fr",
        categorie="piege", title="CONTRAT DE TRAVAIL",
        lines=[
            "Employeur : Atlas Services SARL (fictive)",
            "Salarié : Karim Haddad",
            "Date de début : 15/03/2026",
            "Date de fin : 14/09/2026",
            "Emploi : Ouvrier qualifié",
            "Salaire de base : 1 275,000 dinars par mois",
            "Durée du travail : 48 h/semaine",
            "",
            "Fait à Tunis, le 10/03/2026",
        ],
        fields={
            "employee_name": _v("Karim Haddad"),
            "employer_name": _v("Atlas Services SARL (fictive)"),
            "start_date": _v("15/03/2026", "2026-03-15"),
            "end_date": _v("14/09/2026", "2026-09-14"),
            "signature_date": _v("10/03/2026", "2026-03-10"),
            "job_qualification": _v("Ouvrier qualifié"),
            "base_salary": _v("1 275,000", "1275.000"),
            "salary_unit": _v("par mois", "mensuel"),
            "work_hours_regime": _v("48 h/semaine", "48"),
        },
        note="Piège : aucun type de contrat imprimé, mais une date de fin. contract_type attendu absent : un CDD "
        "n'est jamais déduit d'une date de fin (demande DS4).",
    ),
    FictiveContract(
        doc_id="FICTIF-C04", case_id="DS3-C04", file_name="contrat_fictif_04_salaire_contradictoire.pdf", lang="fr",
        categorie="piege", title="CONTRAT DE TRAVAIL",
        lines=[
            "Employeur : Atlas Services SARL (fictive)",
            "Salarié : Ahmed Ben Salah",
            "Type : CDI",
            "Date d'entrée en fonction : 01/09/2019",
            "Emploi : Agent administratif",
            "Catégorie : 3   Échelon : 2",
            "Salaire de base : 700,000 dinars par mois",
            "Durée du travail : 42 h/semaine",
            "",
            "Fait à Tunis, le 26/08/2019",
        ],
        fields={
            "employee_name": _v("Ahmed Ben Salah"),
            "employer_name": _v("Atlas Services SARL (fictive)"),
            "contract_type": _v("CDI"),
            "start_date": _v("01/09/2019", "2019-09-01"),
            "signature_date": _v("26/08/2019", "2019-08-26"),
            "job_qualification": _v("Agent administratif"),
            "category": _v("3"),
            "grade": _v("2"),
            "base_salary": _v("700,000", "700.000"),
            "salary_unit": _v("par mois", "mensuel"),
            "work_hours_regime": _v("42 h/semaine", "42"),
        },
        note="Contradiction salariale avec la fiche 01 (641,013 imprimé sur la fiche). DS3 renvoie le salaire du "
        "contrat tel qu'imprimé ; le rapprochement et la contradiction relèvent de DS1 et DS4, jamais de DS3.",
    ),
    FictiveContract(
        doc_id="FICTIF-C05", case_id="DS3-C05", file_name="contrat_fictif_05_horaire_divergent.pdf", lang="fr",
        categorie="piege", title="CONTRAT DE TRAVAIL",
        lines=[
            "Employeur : Atlas Services SARL (fictive)",
            "Salarié : Ahmed Ben Salah",
            "Type de contrat : CDI",
            "Date d'entrée en fonction : 01/09/2019",
            "Emploi : Agent administratif",
            "Salaire de base : 641,013 dinars par mois",
            "Durée du travail : 48 heures par semaine",
            "",
            "Fait à Tunis, le 26/08/2019",
        ],
        fields={
            "employee_name": _v("Ahmed Ben Salah"),
            "employer_name": _v("Atlas Services SARL (fictive)"),
            "contract_type": _v("CDI"),
            "start_date": _v("01/09/2019", "2019-09-01"),
            "signature_date": _v("26/08/2019", "2019-08-26"),
            "job_qualification": _v("Agent administratif"),
            "base_salary": _v("641,013", "641.013"),
            "salary_unit": _v("par mois", "mensuel"),
            "work_hours_regime": _v("48 heures par semaine", "48"),
        },
        note="Divergence d'horaire avec la fiche 01 (42 h/semaine imprimé sur la fiche) : DS3 renvoie 48, celui du "
        "contrat ; la divergence est signalée par DS1 et DS4.",
    ),
    FictiveContract(
        doc_id="FICTIF-C06", case_id="DS3-C06", file_name="contrat_fictif_06_salaire_sans_montant.pdf", lang="fr",
        categorie="piege", title="CONTRAT DE TRAVAIL",
        lines=[
            "Employeur : Atlas Services SARL (fictive)",
            "Salarié : Sami Trabelsi",
            "Type de contrat : CDI",
            "Date d'entrée en fonction : 15/03/2017",
            "Emploi : Technicien de maintenance",
            "Catégorie : 5   Échelon : 4",
            "Rémunération : selon la grille de la convention collective applicable",
            "",
            "Fait à Tunis, le 01/03/2017",
        ],
        fields={
            "employee_name": _v("Sami Trabelsi"),
            "employer_name": _v("Atlas Services SARL (fictive)"),
            "contract_type": _v("CDI"),
            "start_date": _v("15/03/2017", "2017-03-15"),
            "signature_date": _v("01/03/2017", "2017-03-01"),
            "job_qualification": _v("Technicien de maintenance"),
            "category": _v("5"),
            "grade": _v("4"),
        },
        note="Citation manquante : la rémunération renvoie à la grille, sans montant imprimé. base_salary attendu "
        "absent (aucune citation possible), jamais calculé à partir de la grille ; aucune convention nommée.",
    ),
    FictiveContract(
        doc_id="FICTIF-C07", case_id="DS3-C07", file_name="contrat_fictif_07_ar.pdf", lang="ar", categorie="partiel",
        title="عقد شغل",
        lines=[
            "المؤجر : شركة الأطلس للخدمات الوهمية",
            "الأجير : هالة المرزوقي",
            "نوع العقد : عقد شغل لمدة غير معينة",
            "تاريخ بداية العمل : 02/01/2020",
            "الخطة : عون استقبال",
            "الصنف : 2 الدرجة : 6",
            "الأجر الأساسي : 612,450 شهري",
            "مدة العمل : 48 ساعة في الأسبوع",
            "",
            "حرر بتونس في 20/12/2019",
        ],
        fields={
            "employee_name": _v("هالة المرزوقي"),
            "employer_name": _v("شركة الأطلس للخدمات الوهمية"),
            "contract_type": _v("عقد شغل لمدة غير معينة", "CDI"),
            "start_date": _v("02/01/2020", "2020-01-02"),
            "signature_date": _v("20/12/2019", "2019-12-20"),
            "job_qualification": _v("عون استقبال"),
            "category": _v("2"),
            "grade": _v("6"),
            "base_salary": _v("612,450", reason="valeur_incoherente"),  # aucune devise imprimée
            "salary_unit": _v("شهري", "mensuel"),
            "work_hours_regime": _v("48 ساعة في الأسبوع", "48"),
        },
        note="Contrat en arabe, PDF natif (lu sans OCR) : « عقد شغل لمدة غير معينة » -> CDI. Le salaire est imprimé "
        "sans devise : base_salary attendu null (valeur_incoherente), citation gardée (revues DS1 et DS4, PR #120).",
    ),
    FictiveContract(
        doc_id="FICTIF-C08", case_id="DS3-C08", file_name="contrat_fictif_08_cdd.docx", lang="fr", categorie="piege",
        title="CONTRAT DE TRAVAIL À DURÉE DÉTERMINÉE",
        lines=[],
        docx=DocxSpec(
            header=[P("Employeur : Carthage Emballages SA (fictive)")],
            body=[
                P(FICTIVE_MARK),
                P("CONTRAT DE TRAVAIL À DURÉE DÉTERMINÉE"),
                P("Salariée : Nour Ayari"),
                P("Type de contrat : CDD"),
                P("Date d'entrée en fonction : 01/04/2026"),
                P("Date de fin du contrat : 30/09/2026"),
                P("Période d'essai : 1 mois"),
                Table([
                    row("Élément", "Valeur"),
                    row("Emploi", "Opératrice de production"),
                    row("Catégorie", "4"),
                    row("Échelon", "1"),
                    [[P("Salaire de base")], [P(Deleted("600,000"), Inserted("590,450"), " dinars par mois")]],
                    row("Prime de présence", "25,000"),
                ]),
                P("Durée du travail : 48 heures par semaine", PAGE),
                P("Le présent contrat est régi par la Convention collective des industries de l'emballage."),
                P("Fait à Sfax, le 25/03/2026"),
            ],
            footer=[P("Carthage Emballages SA (fictive) - document fictif")],
        ),
        fields={
            "employee_name": _v("Nour Ayari"),
            "employer_name": _v("Carthage Emballages SA (fictive)"),
            "contract_type": _v("CDD"),
            "start_date": _v("01/04/2026", "2026-04-01"),
            "end_date": _v("30/09/2026", "2026-09-30"),
            "signature_date": _v("25/03/2026", "2026-03-25"),
            "trial_period": _v("1 mois"),
            "job_qualification": _v("Opératrice de production"),
            "category": _v("4"),
            "grade": _v("1"),
            "base_salary": _v("590,450", "590.450"),
            "salary_unit": _v("par mois", "mensuel"),
            "work_hours_regime": _v("48 heures par semaine", "48"),
            "collective_agreement": _v("Convention collective des industries de l'emballage"),
        },
        pay_lines=[("Prime de présence", None)],
        note="Contrat en DOCX (D45) : employeur dans l'en-tête, emploi, catégorie, échelon et salaire dans un "
        "tableau (une ligne par rangée), convention et signature après un saut de page (page 2). Piège : l'ancien "
        "salaire 600,000 est supprimé en suivi des modifications ; il n'est pas lu, le salaire attendu est 590,450. "
        "La prime de présence est imprimée sans devise : montant attendu null, citée (revues DS1 et DS4, PR #120).",
    ),
]


# ------------------------------------------------------------------ rendu PDF


def _write_line(page: pymupdf.Page, y: float, text: str, arabic: bool) -> None:
    if not text:
        return
    if arabic:
        css, archive = _font_css()
        box = pymupdf.Rect(LEFT, y - 19.5, LEFT + WIDTH, y + 3)
        page.insert_htmlbox(box, f'<p dir="rtl">{text}</p>', css=css, archive=archive, scale_low=1)
    else:
        page.insert_text((LEFT, y), text, fontsize=10)


def write_contract(spec: FictiveContract, out_dir: Path = DOCS_DIR) -> Path:
    """Écrit le contrat dans son format : DOCX s'il a un contenu DOCX, PDF sinon."""
    if spec.docx is not None:
        return write_docx(spec.docx, out_dir / spec.file_name)
    return write_contract_pdf(spec, out_dir)


def write_contract_pdf(spec: FictiveContract, out_dir: Path = DOCS_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    arabic = spec.lang == "ar"
    pdf = pymupdf.open()
    page = pdf.new_page()  # A4
    page.insert_text((LEFT, 50), FICTIVE_MARK, fontsize=8, color=(0.6, 0.6, 0.6))
    _write_line(page, 80, spec.title, arabic)
    for i, text in enumerate(spec.lines):
        _write_line(page, TOP + i * STEP, text, arabic)
    path = out_dir / spec.file_name
    pdf.subset_fonts()
    pdf.set_metadata({"title": spec.file_name, "creator": "9anoun AI - DS3 (document fictif)"})
    pdf.save(path, garbage=4, deflate=True)
    pdf.close()
    return path


# ------------------------------------------------------------------ jeu de référence


def golden_case(spec: FictiveContract, document_type: str = "contrat_travail",
                decision: str = "D44") -> dict[str, Any]:
    """Cas du jeu de référence ; aussi utilisé pour les factures (D112)."""
    unreadable = {name: v.reason for name, v in spec.fields.items() if v.expected is None}
    partial = bool(unreadable) or any(amount is None for _, amount in spec.pay_lines)
    attendu: dict[str, Any] = {
        "issue": "partiel" if partial else "ok",
        "document_type": document_type,
        "fields": {name: v.expected for name, v in spec.fields.items()},
        "pay_lines": [{"label": label, "amount": amount} for label, amount in spec.pay_lines],
    }
    if unreadable:
        attendu["unreadable"] = unreadable
    return {
        "id": spec.case_id,
        "categorie": spec.categorie,
        "certitude": "L",
        "decision": decision,
        "verification_humaine": False,
        "doc_id": spec.doc_id,
        "requete": {"operation": "analyze_document", "expected_type": document_type, "lang": spec.lang,
                    "file_name": spec.file_name},
        "attendu": attendu,
        "texte_imprime": {name: v.printed for name, v in spec.fields.items()},
        "justification": {"document": spec.file_name, "page": 1, "emplacement": spec.emplacement or (
            "une clause par ligne" if spec.docx is None else "une ligne par paragraphe et par rangée de tableau "
            "(pages 1-2)")},
        "note": spec.note,
    }


def build_contracts_golden() -> dict[str, Any]:
    return {
        "version": "ds3_golden_contrats.v0",
        "description": "Jeu de référence DS3 des contrats de travail (D44). Documents fictifs générés par "
        "fictive_contracts.py : les valeurs attendues sont connues exactement. Cas demandés par DS4 : CDI, CDD, type "
        "absent, contradiction salariale et divergence d'horaire avec la fiche 01, citation manquante ; plus un "
        "contrat en arabe et un contrat en DOCX (D45).",
        "conventions": {
            "fields": "valeurs attendues dans la réponse ds3.v2 ; un champ non listé est attendu absent "
            "(null, absent_du_document)",
            "contract_type": "CDI | CDD, seulement à partir du libellé imprimé du type (jamais d'une date de fin)",
            "texte_imprime": "texte tel qu'il est imprimé : ce que Gemini doit recopier",
            "montant": "chaîne à 3 décimales, ex. \"641.013\"",
            "date": "AAAA-MM-JJ",
        },
        "cases": [golden_case(spec) for spec in CONTRACTS],
    }


SOURCE_COLUMNS: Final = ["doc_id", "fichier", "type_document", "langue", "format", "source", "url", "licence",
                         "date_telechargement", "donnees_personnelles", "anonymise", "stockage", "collecte_par",
                         "remarques"]


def write_contract_sources(path: Path = CONTRACTS_SOURCES_FILE, specs: list[FictiveContract] | None = None,
                           document_type: str = "contrat_travail", generator: str = "fictive_contracts.py") -> None:
    with path.open("w", encoding="utf-8", newline="\n") as f:
        writer = csv.DictWriter(f, fieldnames=SOURCE_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for spec in CONTRACTS if specs is None else specs:
            writer.writerow({
                "doc_id": spec.doc_id, "fichier": spec.file_name, "type_document": document_type,
                "langue": spec.lang,
                "format": "pdf_natif" if spec.file_name.endswith(".pdf") else spec.file_name.rsplit(".", 1)[1],
                "source": "fictif", "url": "",
                "licence": "création de l'équipe", "date_telechargement": TODAY, "donnees_personnelles": "non",
                "anonymise": "na", "stockage": "src/document_intelligence/evaluation/golden_sets/documents/",
                "collecte_par": "Hadil", "remarques": f"généré par {generator}",
            })


def main() -> None:
    for spec in CONTRACTS:
        print(f"écrit : {write_contract(spec).name}")
    CONTRACTS_GOLDEN_FILE.write_text(
        json.dumps(build_contracts_golden(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_contract_sources()
    print(f"{len(CONTRACTS)} cas écrits dans {CONTRACTS_GOLDEN_FILE.name} et {CONTRACTS_SOURCES_FILE.name}")


if __name__ == "__main__":
    main()
