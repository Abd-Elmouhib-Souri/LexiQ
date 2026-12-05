"""Factures fictives du jeu de référence DS3 (D112) : documents inventés, réponses connues exactement.

Six cas : une facture française complète (avec un numéro de bon de commande et une date d'échéance à ne pas
confondre), une facture en arabe, une facture en euros (montants non renvoyés), un total TTC imprimé faux (renvoyé
tel quel, avec un avertissement), une facture exonérée sans total hors taxes imprimé (rien n'est calculé), et une
facture en DOCX avec un tableau d'articles et sans devise imprimée.

Toutes les données sont inventées et chaque document porte la mention « DOCUMENT FICTIF ». Même format de
description que les contrats (fictive_contracts.py), même écriture PDF ou DOCX.

Régénérer (depuis la racine du dépôt) :
    python -m src.document_intelligence.evaluation.fictive_invoices
"""

from __future__ import annotations

import json
from typing import Any, Final

from src.document_intelligence.evaluation.docx_writer import DocxSpec, P, Table, row
from src.document_intelligence.evaluation.fictive_contracts import (
    FictiveContract,
    _v,
    golden_case,
    write_contract,
    write_contract_sources,
)
from src.document_intelligence.evaluation.fictive_documents import FICTIVE_MARK, GOLDEN_DIR

INVOICES_GOLDEN_FILE: Final = GOLDEN_DIR / "ds3_golden_factures.v0.json"
INVOICES_SOURCES_FILE: Final = GOLDEN_DIR / "sources_factures.csv"
INCOHERENT: Final = "valeur_incoherente"

FictiveInvoice = FictiveContract  # même description : lignes imprimées, champs attendus, articles (pay_lines)

INVOICES: Final[list[FictiveInvoice]] = [
    FictiveInvoice(
        doc_id="FICTIF-F01", case_id="DS3-F01", file_name="facture_fictive_f01_fr.pdf", lang="fr", categorie="piege",
        title="FACTURE N° F-2026-0142",
        lines=[
            "Fournisseur : Atlas Services SARL (fictive)",
            "Matricule fiscal : 1234567/A/M/000",
            "Client : Cabinet Fictif & Associés",
            "Matricule fiscal client : 7654321/B/P/000",
            "Date de la facture : 15/03/2026",
            "Bon de commande N° BC-2026-889",
            "Date d'échéance : 14/04/2026",
            "",
            "Maintenance informatique (mars 2026)    800,000",
            "Licence logicielle annuelle    450,000",
            "Total HT : 1 250,000 DT",
            "TVA 19 % : 237,500 DT",
            "Timbre fiscal : 1,000 DT",
            "Total TTC : 1 488,500 DT",
        ],
        fields={
            "invoice_number": _v("F-2026-0142"),
            "invoice_date": _v("15/03/2026", "2026-03-15"),
            "due_date": _v("14/04/2026", "2026-04-14"),
            "supplier_name": _v("Atlas Services SARL (fictive)"),
            "supplier_tax_id": _v("1234567/A/M/000"),
            "client_name": _v("Cabinet Fictif & Associés"),
            "client_tax_id": _v("7654321/B/P/000"),
            "currency": _v("DT", "TND"),
            "total_ht": _v("1 250,000", "1250.000"),
            "vat_rate": _v("19 %", "19"),
            "total_vat": _v("237,500", "237.500"),
            "stamp_duty": _v("1,000", "1.000"),
            "total_ttc": _v("1 488,500", "1488.500"),
        },
        pay_lines=[("Maintenance informatique (mars 2026)", "800.000"), ("Licence logicielle annuelle", "450.000")],
        note="Facture complète. Pièges : le numéro du bon de commande (BC-2026-889) n'est pas le numéro de facture, la "
        "date d'échéance n'est pas la date de facture. Total cohérent : 1 250,000 + 237,500 + 1,000 = 1 488,500.",
    ),
    FictiveInvoice(
        doc_id="FICTIF-F02", case_id="DS3-F02", file_name="facture_fictive_f02_ar.pdf", lang="ar", categorie="ok",
        title="فاتورة عدد 207",
        lines=[
            "المزود : شركة الأطلس للخدمات الوهمية",
            "الحريف : مكتب الدراسات الوهمي",
            "تاريخ الفاتورة : 05/02/2026",
            "",
            "خدمات تنظيف 300,000",
            "المبلغ دون اعتبار الأداءات : 300,000 دينار",
            "الأداء على القيمة المضافة 7 : 21,000 دينار",
            "الطابع الجبائي : 1,000 دينار",
            "المبلغ الجملي : 322,000 دينار",
        ],
        fields={
            "invoice_number": _v("207"),
            "invoice_date": _v("05/02/2026", "2026-02-05"),
            "supplier_name": _v("شركة الأطلس للخدمات الوهمية"),
            "client_name": _v("مكتب الدراسات الوهمي"),
            "currency": _v("دينار", "TND"),
            "total_ht": _v("300,000", "300.000"),
            "vat_rate": _v("7"),
            "total_vat": _v("21,000", "21.000"),
            "stamp_duty": _v("1,000", "1.000"),
            "total_ttc": _v("322,000", "322.000"),
        },
        pay_lines=[("خدمات تنظيف", "300.000")],
        note="Facture en arabe, PDF natif (lu sans OCR), TVA 7 %. Total cohérent : 300 + 21 + 1 = 322.",
    ),
    FictiveInvoice(
        doc_id="FICTIF-F03", case_id="DS3-F03", file_name="facture_fictive_f03_eur.pdf", lang="fr", categorie="piege",
        title="FACTURE N° EX-2026-015",
        lines=[
            "Fournisseur : Atlas Services SARL (fictive)",
            "Client : Mediterranean Partners Ltd (fictive)",
            "Date de la facture : 02/03/2026",
            "Devise : EUR",
            "",
            "Audit de conformité    1 500,000 EUR",
            "Total HT : 1 500,000 EUR",
            "TVA 19 % : 285,000 EUR",
            "Total TTC : 1 785,000 EUR",
        ],
        fields={
            "invoice_number": _v("EX-2026-015"),
            "invoice_date": _v("02/03/2026", "2026-03-02"),
            "supplier_name": _v("Atlas Services SARL (fictive)"),
            "client_name": _v("Mediterranean Partners Ltd (fictive)"),
            "currency": _v("EUR", None, INCOHERENT),
            "total_ht": _v("1 500,000", None, INCOHERENT),
            "vat_rate": _v("19 %", "19"),
            "total_vat": _v("285,000", None, INCOHERENT),
            "total_ttc": _v("1 785,000", None, INCOHERENT),
        },
        pay_lines=[("Audit de conformité", None)],
        note="Facture en euros : le contrat ds3.v2 ne porte que des montants en TND. Aucun montant n'est renvoyé "
        "(valeur_incoherente, citation gardée), aucune conversion ; le taux de TVA, qui n'est pas un montant, l'est.",
    ),
    FictiveInvoice(
        doc_id="FICTIF-F04", case_id="DS3-F04", file_name="facture_fictive_f04_total_faux.pdf", lang="fr",
        categorie="piege", title="FACTURE N° F-2026-0188",
        lines=[
            "Fournisseur : Atlas Services SARL (fictive)",
            "Client : Sahel Logistique (fictive)",
            "Date de la facture : 30/03/2026",
            "",
            "Installation réseau    2 000,000",
            "Total HT : 2 000,000 DT",
            "TVA 19 % : 380,000 DT",
            "Timbre fiscal : 1,000 DT",
            "Total TTC : 2 391,000 DT",
        ],
        fields={
            "invoice_number": _v("F-2026-0188"),
            "invoice_date": _v("30/03/2026", "2026-03-30"),
            "supplier_name": _v("Atlas Services SARL (fictive)"),
            "client_name": _v("Sahel Logistique (fictive)"),
            "currency": _v("DT", "TND"),
            "total_ht": _v("2 000,000", "2000.000"),
            "vat_rate": _v("19 %", "19"),
            "total_vat": _v("380,000", "380.000"),
            "stamp_duty": _v("1,000", "1.000"),
            "total_ttc": _v("2 391,000", "2391.000"),
        },
        pay_lines=[("Installation réseau", "2000.000")],
        note="Total TTC imprimé faux : 2 000,000 + 380,000 + 1,000 = 2 381,000, pas 2 391,000. DS3 renvoie le total "
        "imprimé et ajoute un avertissement (écart 10,000 TND) ; il ne corrige rien.",
    ),
    FictiveInvoice(
        doc_id="FICTIF-F05", case_id="DS3-F05", file_name="facture_fictive_f05_exoneree.pdf", lang="fr",
        categorie="piege", title="FACTURE N° F-2026-0311",
        lines=[
            "Fournisseur : Centre de Formation Horizon (fictif)",
            "Client : Atlas Services SARL (fictive)",
            "Date de la facture : 10/04/2026",
            "",
            "Formation professionnelle (3 jours)    600,000",
            "TVA : exonérée",
            "Timbre fiscal : 1,000",
            "Net à payer : 601,000 DT",
        ],
        fields={
            "invoice_number": _v("F-2026-0311"),
            "invoice_date": _v("10/04/2026", "2026-04-10"),
            "supplier_name": _v("Centre de Formation Horizon (fictif)"),
            "client_name": _v("Atlas Services SARL (fictive)"),
            "currency": _v("DT", "TND"),
            "stamp_duty": _v("1,000", "1.000"),
            "total_ttc": _v("601,000", "601.000"),
        },
        pay_lines=[("Formation professionnelle (3 jours)", "600.000")],
        note="Facture exonérée de TVA, sans total hors taxes imprimé : total_ht, vat_rate et total_vat sont attendus "
        "absents. Le montant de l'unique article n'est pas un total hors taxes : rien n'est calculé ni recopié.",
    ),
    FictiveInvoice(
        doc_id="FICTIF-F06", case_id="DS3-F06", file_name="facture_fictive_f06.docx", lang="fr", categorie="ok",
        title="FACTURE N° CE-2026-077",
        lines=[],
        docx=DocxSpec(
            header=[P("Fournisseur : Carthage Emballages SA (fictive)")],
            body=[
                P(FICTIVE_MARK),
                P("FACTURE N° CE-2026-077"),
                P("Matricule fiscal : 7788990/C/A/000"),
                P("Client : Sahel Logistique (fictive)"),
                P("Date : 20/04/2026"),
                P("Échéance : 20/05/2026"),
                Table([
                    row("Désignation", "Quantité", "Montant HT"),
                    row("Cartons 40x30x20", "500", "650,000"),
                    row("Rubans adhésifs", "100", "120,000"),
                    row("Total HT", "", "770,000"),
                    row("TVA 13 %", "", "100,100"),
                    row("Timbre fiscal", "", "1,000"),
                    row("Total TTC", "", "871,100"),
                ]),
            ],
        ),
        fields={
            "invoice_number": _v("CE-2026-077"),
            "invoice_date": _v("20/04/2026", "2026-04-20"),
            "due_date": _v("20/05/2026", "2026-05-20"),
            "supplier_name": _v("Carthage Emballages SA (fictive)"),
            "supplier_tax_id": _v("7788990/C/A/000"),
            "client_name": _v("Sahel Logistique (fictive)"),
            "total_ht": _v("770,000", reason="valeur_incoherente"),
            "vat_rate": _v("13 %", "13"),
            "total_vat": _v("100,100", reason="valeur_incoherente"),
            "stamp_duty": _v("1,000", reason="valeur_incoherente"),
            "total_ttc": _v("871,100", reason="valeur_incoherente"),
        },
        pay_lines=[("Cartons 40x30x20", None), ("Rubans adhésifs", None)],
        note="Facture en DOCX (D45) : fournisseur dans l'en-tête, articles et totaux dans un tableau (une ligne par "
        "rangée). Aucune devise imprimée nulle part : currency attendu absent et, depuis les revues DS1 et DS4 de la "
        "PR #120, aucun montant renvoyé (devise non établie), citations gardées, résultat incomplet. Les autres "
        "champs (numéro, dates, parties, taux de TVA) sont lus.",
    ),
]


def build_invoices_golden() -> dict[str, Any]:
    return {
        "version": "ds3_golden_factures.v0",
        "description": "Jeu de référence DS3 des factures (D112). Documents fictifs générés par fictive_invoices.py : "
        "les valeurs attendues sont connues exactement. Facture complète, arabe, en euros, total TTC faux, exonérée "
        "sans total hors taxes, DOCX avec tableau.",
        "conventions": {
            "fields": "valeurs attendues dans la réponse ds3.v2 ; un champ non listé est attendu absent "
            "(null, absent_du_document)",
            "pay_lines": "articles de la facture : désignation et montant hors taxes de la ligne",
            "currency": "TND seulement ; une autre devise -> null (valeur_incoherente) et aucun montant renvoyé",
            "texte_imprime": "texte tel qu'il est imprimé : ce que Gemini doit recopier",
            "montant": "chaîne à 3 décimales, ex. \"1488.500\"",
            "date": "AAAA-MM-JJ",
        },
        "cases": [_with_issue(golden_case(spec, "facture", "D112")) for spec in INVOICES],
    }


# Issue imposée à un cas dont aucune valeur attendue n'est null mais dont le résultat est incomplet. Vide depuis les
# revues DS1 et DS4 de la PR #120 : DS3-F06 (sans devise) attend désormais ses montants à null.
ISSUES: Final[dict[str, str]] = {}


def _with_issue(case: dict[str, Any]) -> dict[str, Any]:
    if case["id"] in ISSUES:
        case["attendu"]["issue"] = ISSUES[case["id"]]
    return case


def main() -> None:
    for spec in INVOICES:
        print(f"écrit : {write_contract(spec).name}")
    INVOICES_GOLDEN_FILE.write_text(
        json.dumps(build_invoices_golden(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_contract_sources(INVOICES_SOURCES_FILE, INVOICES, "facture", "fictive_invoices.py")
    print(f"{len(INVOICES)} cas écrits dans {INVOICES_GOLDEN_FILE.name} et {INVOICES_SOURCES_FILE.name}")


if __name__ == "__main__":
    main()
