"""Lecteur de tableurs (D113) : XLSX (ce qu'Excel affiche) et CSV ; jeu de référence fictif ; service LIVE.

Les XLSX sont écrits par `evaluation/xlsx_writer.py` (aucune dépendance), comme la fiche fictive DS3-X01.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from src.document_intelligence.contract.v2.models import DS3Response
from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR, FICTIVE_MARK
from src.document_intelligence.evaluation.fictive_tableurs import (
    TABLEURS,
    TABLEURS_GOLDEN_FILE,
    TABLEURS_SOURCES_FILE,
    build_tableurs_golden,
)
from src.document_intelligence.evaluation.xlsx_writer import Cell, Sheet, Value, write_xlsx
from src.document_intelligence.extraction import pipeline
from src.document_intelligence.extraction.assemble import PAYSLIP_FIELDS, PAYSLIP_PROFILE, build_payslip_response
from src.document_intelligence.extraction.gemini import build_prompt
from src.document_intelligence.extraction.normalize import foreign_currency
from src.document_intelligence.reading import tableur_natif
from src.document_intelligence.reading.tableur_natif import (
    TableurError,
    _format_of,
    _number_text,
    read_csv,
    read_xlsx,
)
from src.document_intelligence.service import handle_request
from src.document_intelligence.tests.test_document_intelligence_contracts import SequenceClient, _output, _request
from src.document_intelligence.tests.test_document_intelligence_golden import _perfect_gemini

GOLDEN: dict[str, Any] = json.loads(TABLEURS_GOLDEN_FILE.read_text(encoding="utf-8"))
CASES = {case["id"]: case for case in GOLDEN["cases"]}


def _xlsx(tmp_path: Path, *sheets: Sheet) -> list[tuple[str, str]]:
    doc = read_xlsx(write_xlsx(list(sheets), tmp_path / "classeur.xlsx"))
    return [(line.line_id, line.text) for page in doc.pages for line in page.lines]


# ------------------------------------------------------------ XLSX : ce qu'Excel affiche


def test_one_line_per_row_numbered_like_the_sheet(tmp_path: Path) -> None:
    rows: list[list[Value]] = [["Salarié", "Ahmed Ben Salah"], [], ["Catégorie", 3, None, "Échelon", 2], [None, "seule"]]
    assert _xlsx(tmp_path, Sheet("Paie", rows)) == [
        ("p1_l0", "Paie"), ("p1_l1", "Salarié  Ahmed Ben Salah"), ("p1_l3", "Catégorie  3  Échelon  2"),
        ("p1_l4", "seule")]


def test_each_visible_sheet_is_a_page(tmp_path: Path) -> None:
    doc = read_xlsx(write_xlsx([Sheet("Mars", [["a"]]), Sheet("Avril", [["b"]])], tmp_path / "c.xlsx"))
    assert doc.page_count == 2 and doc.reader == tableur_natif.XLSX_READER
    assert [[line.text for line in page.lines] for page in doc.pages] == [["Mars", "a"], ["Avril", "b"]]
    assert all(line.bbox is None and line.confidence == 1.0 for page in doc.pages for line in page.lines)


def test_shared_inline_and_rich_strings(tmp_path: Path) -> None:
    path = write_xlsx([Sheet("F", [["partagée", Cell("dans la case", inline=True)]])], tmp_path / "c.xlsx")
    rich = '<si><r><t>Salaire </t></r><r><rPr><b/></rPr><t>de base</t></r><rPh><t>X</t></rPh></si>'
    _replace(path, "xl/sharedStrings.xml", '<si><t xml:space="preserve">partagée</t></si>', rich)
    assert [line.text for line in read_xlsx(path).pages[0].lines][1] == "Salaire de base  dans la case"


@pytest.mark.parametrize(("cell", "shown"), [
    (Cell(641.013), "641.013"),  # sans format : la valeur enregistrée
    (Cell(56), "56"),
    (Cell(56, "amount"), "56.000"),  # « #,##0.000 » : 3 décimales, sans séparateur de milliers
    (Cell(1275, "amount"), "1275.000"),
    (Cell(63.98579340000001, "amount"), "63.986"),  # arrondi comme Excel l'affiche
    (Cell(0.19, "percent"), "19%"),
    (Cell(0.0918, "percent2"), "9.18%"),
    (Cell(date(2019, 9, 1)), "01/09/2019"),
    (Cell(True), "VRAI"),
    (Cell("#DIV/0!", formula="1/0"), "#DIV/0!"),
])
def test_values_are_shown_as_excel_displays_them(tmp_path: Path, cell: Cell, shown: str) -> None:
    assert _xlsx(tmp_path, Sheet("F", [["Valeur", cell]]))[1] == ("p1_l1", f"Valeur  {shown}")


@pytest.mark.parametrize(("code", "stored", "shown"), [
    ("#,##0.000", "1785", "1785.000"), ("0.00", "2.5", "2.50"), ("0", "56.4", "56"), ("0.0%", "0.185", "18.5%"),
    ("General", "641.013", "641.013"), ("@", "5", "5"), ("0.00E+00", "12345", "12345"),
    # dates : seul ce que le format affiche, en français (revue DS5 de la PR #123)
    ("dd/mm/yyyy", "43709", "01/09/2019"), ("[$-fr-FR]d mmmm yyyy", "43709", "1 septembre 2019"),
    ("mmm-yy", "44562", "janv.-22"), ("mmmm yyyy", "44562", "janvier 2022"), ("d-mmm", "43709", "1-sept."),
    ("dd/mm/yyyy hh:mm", "43709.5", "01/09/2019 12:00"), ("h:mm AM/PM", "0.75", "6:00 PM"),
    ("[h]:mm", "1.5", "36:00"), ("mm:ss", "0.0006944", "01:00"),
    # textes du format gardés : devises, unités
    ('#,##0.000 "€"', "1785", "1785.000 €"), ("[$EUR] #,##0.000", "1785", "EUR 1785.000"),
    ("[$€-40C] #,##0.000", "1785", "€ 1785.000"), ('#,##0.000\\ "DT"', "1785", "1785.000 DT"),
    ('0.000" TND";-0.000" TND"', "-3.5", "-3.500 TND"),
    # sections : négatif et zéro écrits comme le format le demande
    ("#,##0.000;(#,##0.000)", "-12.5", "(12.500)"), ("#,##0.000;(#,##0.000)", "12.5", "12.500"),
    ('#,##0.000;-#,##0.000;"-"', "0", "-"), ("[Red]#,##0.00", "-3", "-3.00"),
    # revue DS5 de la PR #123 : zéros obligatoires et texte entre les chiffres (matricules saisis comme nombres)
    ("00000", "42", "00042"), ("000-000", "123456", "123-456"), ("00 000 000", "1234567", "01 234 567"),
    ('"CNSS "00000000-00', "123456789", "CNSS 01234567-89"), ("000-000", "1234567", "1234-567"),
    ("0.0?", "1.5", "1.5 "), ("#.##", "0.5", ".5"), ("0%", "0.19", "19%"),
])
def test_values_follow_their_number_format(code: str, stored: str, shown: str) -> None:
    assert _number_text(stored, _format_of(code), False) == shown


def test_month_and_year_only_date_never_invents_a_day(tmp_path: Path) -> None:
    from src.document_intelligence.extraction.normalize import normalize_date

    line = _xlsx(tmp_path, Sheet("F", [["Période", Cell(date(2022, 1, 1), "mmm-yy")]]))[1][1]
    assert line == "Période  janv.-22"
    assert normalize_date("janv.-22") is None  # D33 : année sur 2 chiffres, aucun jour imprimé -> null


def test_currency_of_the_number_format_reaches_the_extractor(tmp_path: Path) -> None:
    rows: list[list[Value]] = [["Salaire de base", Cell(641.013, '#,##0.000 "€"')],
                               ["Total TTC", Cell(1785, "[$EUR] #,##0.000")]]
    lines = [text for _, text in _xlsx(tmp_path, Sheet("F", rows))]
    assert lines[1:] == ["Salaire de base  641.013 €", "Total TTC  EUR 1785.000"]
    assert all(foreign_currency(text) for text in lines[1:])  # jamais rendus comme des dinars (PR #120, #122)


def test_dates_follow_the_1904_system_when_set(tmp_path: Path) -> None:
    path = write_xlsx([Sheet("F", [["Date", Cell(date(2019, 9, 1))]])], tmp_path / "c.xlsx")
    serial_1900 = (date(2019, 9, 1) - date(1899, 12, 30)).days
    _replace(path, "xl/workbook.xml", "<sheets>", '<workbookPr date1904="1"/><sheets>')
    _replace(path, "xl/worksheets/sheet1.xml", f"<v>{serial_1900}</v>",
             f"<v>{(date(2019, 9, 1) - date(1904, 1, 1)).days}</v>")
    assert read_xlsx(path).pages[0].lines[1].text == "Date  01/09/2019"


def test_formulas_give_their_saved_value_or_a_warning(tmp_path: Path) -> None:
    doc = read_xlsx(write_xlsx([Sheet("F", [["Brut", Cell(697.013, "amount", "B2+B3")],
                                            ["Jamais calculée", Cell(None, "amount", "B1*2")]])], tmp_path / "c.xlsx"))
    assert [line.text for line in doc.pages[0].lines] == ["F", "Brut  697.013", "Jamais calculée"]
    assert any("1 formule(s) sans valeur" in w for w in doc.warnings)


def test_hidden_sheets_rows_and_columns_are_not_read(tmp_path: Path) -> None:
    sheets = [Sheet("Paie", [["Salaire de base", 641.013, "ancien : 600"], ["Ancien salaire", 600]],
                    hidden_rows={2}, hidden_columns={3}),
              Sheet("Brouillon", [["Salaire de base", 600]], hidden=True)]
    doc = read_xlsx(write_xlsx(sheets, tmp_path / "c.xlsx"))
    assert "600" not in doc.full_text() and doc.page_count == 1
    assert doc.warnings == ["Feuille(s) masquée(s) non lue(s) : Brouillon.",
                            ("1 rangée(s) et 1 case(s) de colonnes masquées non lues : seul ce qu'Excel affiche est "
                             "lu.")]


def test_rows_beyond_the_limit_are_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tableur_natif, "MAX_ROWS", 3)
    doc = read_xlsx(write_xlsx([Sheet("F", [[f"r{i}"] for i in range(1, 6)])], tmp_path / "c.xlsx"))
    assert [line.text for line in doc.pages[0].lines] == ["F", "r1", "r2", "r3"]
    assert any("Plus de 3 rangées" in w for w in doc.warnings)


# ------------------------------------------------------------ XLSX cassés ou piégés


def _replace(path: Path, part: str, old: str, new: str) -> None:
    with zipfile.ZipFile(path) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    text = files[part].decode("utf-8")
    assert old in text
    files[part] = text.replace(old, new, 1).encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)


def test_not_a_zip_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "faux.xlsx"
    path.write_bytes(b"Nom;Montant\n")
    with pytest.raises(TableurError, match="archive XLSX"):
        read_xlsx(path)


def test_missing_workbook_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "vide.xlsx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("autre.txt", "x")
    with pytest.raises(TableurError, match="workbook.xml manquant"):
        read_xlsx(path)


def test_invalid_xml_and_external_entities_are_refused(tmp_path: Path) -> None:
    path = write_xlsx([Sheet("F", [["a"]])], tmp_path / "c.xlsx")
    _replace(path, "xl/worksheets/sheet1.xml", "<sheetData>", '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
             "<sheetData>&e;")
    with pytest.raises(TableurError, match="XML invalide"):
        read_xlsx(path)


def test_oversized_part_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = write_xlsx([Sheet("F", [["x" * 2000]])], tmp_path / "c.xlsx")
    monkeypatch.setattr(tableur_natif, "MAX_XML_BYTES", 500)
    with pytest.raises(TableurError, match="trop grosse"):
        read_xlsx(path)


# ------------------------------------------------------------ CSV


def _csv(tmp_path: Path, data: bytes) -> list[tuple[str, str]]:
    path = tmp_path / "export.csv"
    path.write_bytes(data)
    doc = read_csv(path)
    assert doc.page_count == 1 and doc.reader == tableur_natif.CSV_READER
    return [(line.line_id, line.text) for line in doc.pages[0].lines]


@pytest.mark.parametrize("sep", [";", ",", "\t", "|"])
def test_csv_separator_is_detected(tmp_path: Path, sep: str) -> None:
    data = sep.join(["Rubrique", "Montant"]) + "\n" + sep.join(["Salaire de base", "424"]) + "\n"
    assert _csv(tmp_path, data.encode()) == [("p1_l1", "Rubrique  Montant"), ("p1_l2", "Salaire de base  424")]


def test_csv_keeps_values_as_written_and_row_numbers(tmp_path: Path) -> None:
    data = '﻿Salarié;Leila Hamdi\n;\n"Libellé; avec point-virgule";"1 275,000"\r\n'.encode()
    assert _csv(tmp_path, data) == [("p1_l1", "Salarié  Leila Hamdi"),
                                    ("p1_l3", "Libellé; avec point-virgule  1 275,000")]


def test_csv_not_in_utf8_is_read_as_windows_1256(tmp_path: Path) -> None:
    path = tmp_path / "export.csv"
    path.write_bytes("الأجر الأساسي;Salaire de base;520,300\n".encode("cp1256"))
    doc = read_csv(path)
    assert doc.pages[0].lines[0].text == "الأجر الأساسي  Salaire de base  520,300"
    assert doc.warnings and "Windows-1256" in doc.warnings[0]


def test_utf16_or_binary_csv_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "export.csv"
    path.write_bytes("Nom;Montant\n".encode("utf-16"))
    with pytest.raises(TableurError, match="pas un fichier texte"):
        read_csv(path)


# ------------------------------------------------------------ jeu de référence


def test_tableurs_golden_file_is_up_to_date() -> None:
    assert GOLDEN == json.loads(json.dumps(build_tableurs_golden(), ensure_ascii=False)), (
        "Relancer : python -m src.document_intelligence.evaluation.fictive_tableurs"
    )


def test_every_spreadsheet_is_registered_and_fictive() -> None:
    registered = TABLEURS_SOURCES_FILE.read_text(encoding="utf-8")
    for spec in TABLEURS:
        assert spec.file_name in registered
        doc = pipeline.read_document(DOCS_DIR / spec.file_name, spec.doc_id)
        assert FICTIVE_MARK in [line.text for page in doc.pages for line in page.lines][:2]
        assert set(spec.fields) <= set(PAYSLIP_FIELDS)


def test_hidden_old_salary_of_x01_is_never_read() -> None:
    doc = pipeline.read_document(DOCS_DIR / CASES["DS3-X01"]["requete"]["file_name"], "FICTIF-X01")
    assert "600" not in doc.full_text() and "Brouillon" not in doc.full_text()
    assert len(doc.warnings) == 2  # feuille masquée, rangée masquée


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_spreadsheet_payslip_pipeline_gives_the_expected_answer(case_id: str) -> None:
    case = CASES[case_id]
    doc = pipeline.read_document(DOCS_DIR / case["requete"]["file_name"], case["doc_id"])
    response = build_payslip_response(_request(case, "fiche_de_paie"), doc, _perfect_gemini(case, doc),
                                      profile=PAYSLIP_PROFILE)
    DS3Response.model_validate(response)
    assert response["status"] == "ok"
    fields = response["result"]["fields"]
    for name in PAYSLIP_FIELDS:
        assert fields[name]["value"] == case["attendu"]["fields"].get(name), name
    assert [(p["label"], p["amount"]) for p in response["result"]["pay_lines"]] == [
        (p["label"], p["amount"]) for p in case["attendu"]["pay_lines"]]
    assert response["result"]["complete"] is True
    citation = {c["citation_id"]: c for c in response["citations"]}[fields["base_salary"]["citation_id"]]
    assert citation["bbox"] is None and citation["citation_id"] in ("p1_l15", "p1_l12")  # rangée du tableur


def test_prompt_shows_the_sheet_and_row_numbers() -> None:
    doc = pipeline.read_document(DOCS_DIR / CASES["DS3-X01"]["requete"]["file_name"], "FICTIF-X01")
    prompt = build_prompt(doc)
    assert "[p1_l0] Paie mars 2026" in prompt and "[p1_l15] Salaire de base  641.013" in prompt


# ------------------------------------------------------------ service LIVE


class _NoOcr:
    def lookup_or_start(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("un tableur ne passe jamais par l'OCR")


def _store(tmp_path: Path, case: dict[str, Any], source: Path | None = None) -> None:
    name = case["requete"]["file_name"]
    folder = tmp_path / "cards" / "case_042" / "documents" / case["doc_id"]
    folder.mkdir(parents=True)
    shutil.copy(source or DOCS_DIR / name, folder / name)


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_live_service_reads_spreadsheet_payslips(tmp_path: Path, case_id: str) -> None:
    case = CASES[case_id]
    _store(tmp_path, case)
    doc = pipeline.read_document(DOCS_DIR / case["requete"]["file_name"], case["doc_id"])
    client = SequenceClient(_output(case, doc, PAYSLIP_FIELDS, "fiche_de_paie"))
    response = handle_request(_request(case, "fiche_de_paie").model_dump(mode="json"), storage_root_dir=tmp_path,
                              client=client, ocr_backend=_NoOcr())
    DS3Response.model_validate(response)
    assert response["status"] == "ok" and response["mode"] == "live"
    assert response["result"]["fields"]["base_salary"]["value"] == case["attendu"]["fields"]["base_salary"]


def test_live_service_refuses_a_broken_xlsx(tmp_path: Path) -> None:
    case = CASES["DS3-X01"]
    broken = tmp_path / "casse.xlsx"
    broken.write_bytes(b"PK\x03\x04 archive coupee")
    _store(tmp_path, case, broken)
    response = handle_request(_request(case, "fiche_de_paie").model_dump(mode="json"), storage_root_dir=tmp_path,
                              client=SequenceClient(), ocr_backend=_NoOcr())
    assert response["status"] == "refus"
    assert (response["ds3_code"], response["refus"]["code"]) == ("FILE_EMPTY_OR_CORRUPTED", "PARAM_INVALIDE")


@pytest.mark.parametrize("name", ["paie.xls", "paie.xlsm", "paie.ods"])
def test_other_spreadsheet_formats_stay_refused(tmp_path: Path, name: str) -> None:
    case = {**CASES["DS3-X01"], "requete": {**CASES["DS3-X01"]["requete"], "file_name": name}}
    response = handle_request(_request(case, "fiche_de_paie").model_dump(mode="json"), storage_root_dir=tmp_path,
                              client=SequenceClient())
    assert (response["status"], response["ds3_code"]) == ("refus", "UNSUPPORTED_FORMAT")
