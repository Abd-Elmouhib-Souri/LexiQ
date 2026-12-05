"""Lecteur DOCX (D45) : texte natif d'un document Word, sans OCR, sans bbox ; service LIVE ; fichiers piégés.

Les DOCX sont écrits par `evaluation/docx_writer.py` (aucune dépendance), comme le contrat fictif DS3-C08.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from typing import Any

import pytest

from src.document_intelligence.contract.v2.models import DS3Response
from src.document_intelligence.evaluation.docx_writer import (
    BREAK,
    IMAGE,
    PAGE,
    TAB,
    Deleted,
    DocxSpec,
    Inserted,
    P,
    Table,
    TextBox,
    row,
    write_docx,
)
from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR
from src.document_intelligence.extraction import pipeline
from src.document_intelligence.extraction.assemble import CONTRACT_FIELDS
from src.document_intelligence.reading import docx_natif
from src.document_intelligence.reading.docx_natif import DocxError, read_docx
from src.document_intelligence.service import handle_request
from src.document_intelligence.tests.test_document_intelligence_contracts import (
    CASES,
    SequenceClient,
    _output,
    _request,
)


def _lines(spec: DocxSpec, tmp_path: Path) -> list[tuple[int, str]]:
    doc = read_docx(write_docx(spec, tmp_path / "doc.docx"))
    return [(line.page, line.text) for page in doc.pages for line in page.lines]


# ------------------------------------------------------------ lecture


def test_paragraphs_tabs_and_manual_line_breaks(tmp_path: Path) -> None:
    spec = DocxSpec(body=[P("Salarié :  Ahmed   Ben Salah "), P("Salaire de base", TAB, "641,013"),
                          P("Ligne 1", BREAK, "Ligne 2"), P(""), P("Fin")])
    assert _lines(spec, tmp_path) == [(1, "Salarié : Ahmed Ben Salah"), (1, "Salaire de base  641,013"),
                                      (1, "Ligne 1"), (1, "Ligne 2"), (1, "Fin")]


def test_page_breaks_give_the_logical_page(tmp_path: Path) -> None:
    spec = DocxSpec(body=[P("Page 1", PAGE, "Page 2"), P("Encore 2"), P("Page 3", page_break_before=True),
                          P(PAGE), P("Page 4")])
    doc = read_docx(write_docx(spec, tmp_path / "doc.docx"))
    assert [(line.line_id, line.text) for page in doc.pages for line in page.lines] == [
        ("p1_l1", "Page 1"), ("p2_l1", "Page 2"), ("p2_l2", "Encore 2"), ("p3_l1", "Page 3"), ("p4_l1", "Page 4")]
    assert doc.page_count == 4 and all(page.kind == "texte" for page in doc.pages)


def test_page_break_at_the_top_of_a_page_does_not_create_an_empty_page(tmp_path: Path) -> None:
    spec = DocxSpec(body=[P("Titre", page_break_before=True), P("Suite")])
    assert _lines(spec, tmp_path) == [(1, "Titre"), (1, "Suite")]


def test_table_rows_become_one_line_each(tmp_path: Path) -> None:
    spec = DocxSpec(body=[Table([row("Catégorie", "3"), row("", "vide à gauche"),
                                 [[P("Prime"), P("de transport")], [P("56,000")]]])])
    assert _lines(spec, tmp_path) == [(1, "Catégorie  3"), (1, "vide à gauche"), (1, "Prime de transport  56,000")]


def test_nested_table_is_read_with_its_cell(tmp_path: Path) -> None:
    path = write_docx(DocxSpec(body=[Table([row("Rubrique", "Montant")])]), tmp_path / "doc.docx")
    inner = ("<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Base</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>424,100</w:t>"
             "</w:r></w:p></w:tc></w:tr></w:tbl>")
    _replace_in_part(path, "word/document.xml", "<w:t xml:space=\"preserve\">Montant</w:t></w:r></w:p>",
                     "<w:t xml:space=\"preserve\">Montant</w:t></w:r></w:p>" + inner)
    assert [line.text for line in read_docx(path).pages[0].lines] == ["Rubrique  Montant Base 424,100"]


def test_tracked_changes_keep_only_the_current_text(tmp_path: Path) -> None:
    spec = DocxSpec(body=[P("Salaire de base : ", Deleted("600,000"), Inserted("641,013"), " dinars")])
    assert _lines(spec, tmp_path) == [(1, "Salaire de base : 641,013 dinars")]


def test_text_box_is_read_once(tmp_path: Path) -> None:
    spec = DocxSpec(body=[P("Avant", TextBox([P("Catégorie : 3")])), P("Après")])
    assert _lines(spec, tmp_path) == [(1, "Avant"), (1, "Catégorie : 3"), (1, "Après")]


def test_header_first_footer_last_each_text_once(tmp_path: Path) -> None:
    spec = DocxSpec(header=[P("Employeur : Atlas"), P("Employeur : Atlas")], body=[P("Corps"), P("x", PAGE, "y")],
                    footer=[P("Pied")])
    assert _lines(spec, tmp_path) == [(1, "Employeur : Atlas"), (1, "Corps"), (1, "x"), (2, "y"), (2, "Pied")]


def test_content_controls_are_read(tmp_path: Path) -> None:
    path = write_docx(DocxSpec(body=[P("Avant")]), tmp_path / "doc.docx")
    sdt = "<w:sdt><w:sdtPr/><w:sdtContent><w:p><w:r><w:t>Champ du modèle</w:t></w:r></w:p></w:sdtContent></w:sdt>"
    _replace_in_part(path, "word/document.xml", "<w:sectPr>", sdt + "<w:sectPr>")
    assert [line.text for line in read_docx(path).pages[0].lines] == ["Avant", "Champ du modèle"]


def test_field_codes_are_not_read_only_their_result(tmp_path: Path) -> None:
    path = write_docx(DocxSpec(body=[P("Date : ")]), tmp_path / "doc.docx")
    field = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> DATE \\@ "dd/MM/yyyy" </w:instrText>'
             '</w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>26/08/2019</w:t></w:r>'
             '<w:r><w:fldChar w:fldCharType="end"/></w:r>')
    _replace_in_part(path, "word/document.xml", "Date : </w:t></w:r>", "Date : </w:t></w:r>" + field)
    assert [line.text for line in read_docx(path).pages[0].lines] == ["Date : 26/08/2019"]


def test_arabic_lines_are_detected_and_presentation_forms_cleaned(tmp_path: Path) -> None:
    spec = DocxSpec(body=[P("الأجر الأساسي : 612,450", rtl=True), P("ﺍﻟﺼﻨﻒ : 2", rtl=True)])
    doc = read_docx(write_docx(spec, tmp_path / "doc.docx"))
    lines = doc.pages[0].lines
    assert [line.text for line in lines] == ["الأجر الأساسي : 612,450", "الصنف : 2"]
    assert {line.language for line in lines} == {"ar"}


def test_lines_are_native_without_bbox(tmp_path: Path) -> None:
    doc = read_docx(write_docx(DocxSpec(body=[P("Texte")]), tmp_path / "doc.docx"), document_id="doc_1")
    line = doc.pages[0].lines[0]
    assert (line.bbox, line.confidence, line.source) == (None, 1.0, "natif")
    assert doc.document_id == "doc_1" and doc.reader == docx_natif.READER_NAME and not doc.warnings
    assert (doc.pages[0].width, doc.pages[0].height) == (0.0, 0.0)


def test_images_are_reported_not_read(tmp_path: Path) -> None:
    doc = read_docx(write_docx(DocxSpec(body=[P("Signature :", IMAGE)]), tmp_path / "doc.docx"))
    assert [line.text for line in doc.pages[0].lines] == ["Signature :"]
    assert doc.warnings and "1 image(s)" in doc.warnings[0]


def test_empty_document_has_one_empty_page(tmp_path: Path) -> None:
    doc = read_docx(write_docx(DocxSpec(body=[P("")]), tmp_path / "doc.docx"))
    assert doc.page_count == 1 and doc.pages[0].kind == "vide" and not doc.pages[0].lines


# ------------------------------------------------------------ fichiers cassés ou piégés


def _replace_in_part(path: Path, part: str, old: str, new: str) -> None:
    with zipfile.ZipFile(path) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    text = files[part].decode("utf-8")
    assert old in text
    files[part] = text.replace(old, new, 1).encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)


def test_not_a_zip_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "faux.docx"
    path.write_bytes(b"%PDF-1.7 pas un docx")
    with pytest.raises(DocxError, match="archive DOCX"):
        read_docx(path)


def test_zip_without_document_part_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "vide.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("autre.txt", "x")
    with pytest.raises(DocxError, match="manquant"):
        read_docx(path)


def test_invalid_xml_is_refused(tmp_path: Path) -> None:
    path = write_docx(DocxSpec(body=[P("Texte")]), tmp_path / "doc.docx")
    _replace_in_part(path, "word/document.xml", "<w:body>", "<w:body><w:p>")
    with pytest.raises(DocxError, match="XML invalide"):
        read_docx(path)


def test_external_entities_are_never_resolved(tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET", encoding="utf-8")
    path = write_docx(DocxSpec(body=[P("Texte")]), tmp_path / "doc.docx")
    _replace_in_part(path, "word/document.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
                     f'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x SYSTEM "file://{secret.as_posix()}">]>')
    _replace_in_part(path, "word/document.xml", ">Texte<", ">&x;<")
    with pytest.raises(DocxError):
        read_docx(path)


def test_oversized_part_is_refused_before_reading(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = write_docx(DocxSpec(body=[P("Texte " * 200)]), tmp_path / "doc.docx")
    monkeypatch.setattr(docx_natif, "MAX_XML_BYTES", 500)
    with pytest.raises(DocxError, match="trop grosse"):
        read_docx(path)


# ------------------------------------------------------------ chaîne et service LIVE


class _NoOcr:
    def lookup_or_start(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("un DOCX ne passe jamais par l'OCR")


def test_docx_never_goes_to_ocr() -> None:
    path = DOCS_DIR / CASES["DS3-C08"]["requete"]["file_name"]
    doc = pipeline.read_document(path, "FICTIF-C08", ocr_backend=_NoOcr(), card_id="case_042")
    assert doc.reader == docx_natif.READER_NAME and not doc.warnings


def _store(tmp_path: Path, case: dict[str, Any], source: Path | None = None) -> None:
    name = case["requete"]["file_name"]
    folder = tmp_path / "cards" / "case_042" / "documents" / case["doc_id"]
    folder.mkdir(parents=True)
    shutil.copy(source or DOCS_DIR / name, folder / name)


def test_live_service_reads_a_docx_contract_with_citations_without_bbox(tmp_path: Path) -> None:
    case = CASES["DS3-C08"]
    _store(tmp_path, case)
    doc = read_docx(DOCS_DIR / case["requete"]["file_name"])
    client = SequenceClient(_output(case, doc, CONTRACT_FIELDS, "contrat_travail"))
    response = handle_request(_request(case).model_dump(mode="json"), storage_root_dir=tmp_path, client=client,
                              ocr_backend=_NoOcr())
    DS3Response.model_validate(response)
    assert response["status"] == "ok" and response["mode"] == "live"
    fields = response["result"]["fields"]
    assert (fields["contract_type"]["value"], fields["base_salary"]["value"]) == ("CDD", "590.450")
    citations = {c["citation_id"]: c for c in response["citations"]}
    salary = citations[fields["base_salary"]["citation_id"]]
    assert salary["bbox"] is None and salary["page"] == 1
    assert salary["excerpt"] == "Salaire de base  590,450 dinars par mois"
    assert citations[fields["signature_date"]["citation_id"]]["page"] == 2


def test_live_service_refuses_a_broken_docx(tmp_path: Path) -> None:
    case = CASES["DS3-C08"]
    broken = tmp_path / "casse.docx"
    broken.write_bytes(b"PK\x03\x04 archive coupee")
    _store(tmp_path, case, broken)
    response = handle_request(_request(case).model_dump(mode="json"), storage_root_dir=tmp_path,
                              client=SequenceClient(), ocr_backend=_NoOcr())
    DS3Response.model_validate(response)
    assert response["status"] == "refus"
    assert (response["ds3_code"], response["refus"]["code"]) == ("FILE_EMPTY_OR_CORRUPTED", "PARAM_INVALIDE")


# ------------------------------------------------------------ revue DS1 de la PR #121 : seulement ce qui est affiché

_W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _add_part(path: Path, name: str, content: str) -> None:
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr(name, content)


def test_orphan_header_part_is_never_read(tmp_path: Path) -> None:
    path = write_docx(DocxSpec(header=[P("Employeur : Atlas")], body=[P("Contrat actuel")]), tmp_path / "doc.docx")
    _add_part(path, "word/header99.xml",
              f"<w:hdr {_W_NS}><w:p><w:r><w:t>Ancien salaire : 9999,000 dinars</w:t></w:r></w:p></w:hdr>")
    doc = read_docx(path)
    assert [line.text for line in doc.pages[0].lines] == ["Employeur : Atlas", "Contrat actuel"]  # en-tête actif lu
    assert "9999" not in doc.full_text()
    assert any("word/header99.xml" in w for w in doc.warnings)


def test_header_without_section_reference_is_not_read(tmp_path: Path) -> None:
    path = write_docx(DocxSpec(header=[P("Employeur : Atlas")], body=[P("Contrat actuel")]), tmp_path / "doc.docx")
    _replace_in_part(path, "word/document.xml", '<w:headerReference w:type="default" r:id="rIdHeader"/>', "")
    assert read_docx(path).full_text().count("Atlas") == 0


def _box(paragraph: str) -> str:
    return ('<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wps:txbx><w:txbxContent>'
            f'<w:p><w:r><w:t>{paragraph}</w:t></w:r></w:p></w:txbxContent></wps:txbx></w:drawing></mc:Choice>'
            "</mc:AlternateContent></w:r>")


@pytest.mark.parametrize("wrapper", ["w:del", "w:moveFrom"])
def test_deleted_or_moved_text_box_is_never_read(tmp_path: Path, wrapper: str) -> None:
    path = write_docx(DocxSpec(body=[P("Avant")]), tmp_path / "doc.docx")
    box = f'<{wrapper} w:id="9" w:author="RH">{_box("Salaire supprime : 8888,000 dinars")}</{wrapper}>'
    _replace_in_part(path, "word/document.xml", "Avant</w:t></w:r>", "Avant</w:t></w:r>" + box)
    doc = read_docx(path)
    assert "8888" not in doc.full_text()  # jamais transmis à Gemini
    assert [line.text for line in doc.pages[0].lines] == ["Avant"]


def test_inserted_text_box_is_read(tmp_path: Path) -> None:
    path = write_docx(DocxSpec(body=[P("Avant")]), tmp_path / "doc.docx")
    box = f'<w:ins w:id="9" w:author="RH">{_box("Salaire de base : 641,013 dinars")}</w:ins>'
    _replace_in_part(path, "word/document.xml", "Avant</w:t></w:r>", "Avant</w:t></w:r>" + box)
    assert [line.text for line in read_docx(path).pages[0].lines] == ["Avant", "Salaire de base : 641,013 dinars"]


def test_hidden_text_is_never_read(tmp_path: Path) -> None:
    path = write_docx(DocxSpec(body=[P("Salaire de base : 641,013 dinars")]), tmp_path / "doc.docx")
    hidden = '<w:r><w:rPr><w:vanish/></w:rPr><w:t xml:space="preserve"> (ancien : 600,000)</w:t></w:r>'
    _replace_in_part(path, "word/document.xml", "641,013 dinars</w:t></w:r>", "641,013 dinars</w:t></w:r>" + hidden)
    doc = read_docx(path)
    assert [line.text for line in doc.pages[0].lines] == ["Salaire de base : 641,013 dinars"]
    assert any("1 passage(s) de texte masqué" in w for w in doc.warnings)


def test_image_in_deleted_text_is_not_counted(tmp_path: Path) -> None:
    path = write_docx(DocxSpec(body=[P("Signature :")]), tmp_path / "doc.docx")
    image = ('<w:del w:id="9" w:author="RH"><w:r><w:drawing><wp:inline><a:graphic><a:graphicData>'
             '<a:blip r:embed="rIdImage"/></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:del>')
    _replace_in_part(path, "word/document.xml", "Signature :</w:t></w:r>", "Signature :</w:t></w:r>" + image)
    assert not read_docx(path).warnings


# ------------------------------------------------------------ revue DS4 de la PR #121 : en-têtes vraiment affichés

_OLD_SALARY = "Salaire : 9999,000 TND"
_SECT = '<w:sectPr><w:headerReference w:type="default" r:id="rIdHeader"/>'


def _docx_with_extra_header(tmp_path: Path, rid: str = "rIdOld") -> Path:
    """DOCX fictif : en-tête actif « Employeur : Atlas », corps « Contrat actuel », et une deuxième partie d'en-tête
    (word/header2.xml, relation `rid`) qui porte un ancien salaire."""
    path = write_docx(DocxSpec(header=[P("Employeur : Atlas")], body=[P("Contrat actuel")]), tmp_path / "doc.docx")
    _add_part(path, "word/header2.xml", f"<w:hdr {_W_NS}><w:p><w:r><w:t>{_OLD_SALARY}</w:t></w:r></w:p></w:hdr>")
    _replace_in_part(path, "word/_rels/document.xml.rels", "</Relationships>",
                     f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                     'relationships/header" Target="header2.xml"/></Relationships>')
    return path


def _texts(path: Path) -> list[str]:
    return [line.text for page in read_docx(path).pages for line in page.lines]


def test_header_kept_only_in_old_section_properties_is_never_read(tmp_path: Path) -> None:
    """HISTORICAL_SECTION_HEADER : référence gardée seulement dans w:sectPrChange (suivi des modifications)."""
    path = _docx_with_extra_header(tmp_path)
    old = ('<w:sectPrChange w:id="7" w:author="RH"><w:sectPr>'
           '<w:headerReference w:type="default" r:id="rIdOld"/></w:sectPr></w:sectPrChange>')
    _replace_in_part(path, "word/document.xml", '<w:pgSz w:w="11906" w:h="16838"/>',
                     f'<w:pgSz w:w="11906" w:h="16838"/>{old}')
    doc = read_docx(path)
    assert _texts(path) == ["Employeur : Atlas", "Contrat actuel"]
    assert "9999" not in doc.full_text()
    assert any("jamais affiché" in w and "word/header2.xml" in w for w in doc.warnings)


def test_first_page_header_without_title_page_is_never_read(tmp_path: Path) -> None:
    """INACTIVE_FIRST_PAGE_HEADER : en-tête « first » alors que w:titlePg n'est pas actif."""
    path = _docx_with_extra_header(tmp_path)
    _replace_in_part(path, "word/document.xml", _SECT, _SECT + '<w:headerReference w:type="first" r:id="rIdOld"/>')
    doc = read_docx(path)
    assert _texts(path) == ["Employeur : Atlas", "Contrat actuel"]
    assert "9999" not in doc.full_text()
    assert any("jamais affiché" in w and "word/header2.xml" in w for w in doc.warnings)


@pytest.mark.parametrize("title_pg", ['<w:titlePg w:val="0"/>', '<w:titlePg w:val="false"/>'])
def test_title_page_switched_off_keeps_the_first_header_inactive(tmp_path: Path, title_pg: str) -> None:
    path = _docx_with_extra_header(tmp_path)
    _replace_in_part(path, "word/document.xml", _SECT,
                     _SECT + '<w:headerReference w:type="first" r:id="rIdOld"/>' + title_pg)
    assert "9999" not in read_docx(path).full_text()


def test_first_page_header_with_title_page_is_read_and_default_is_flagged(tmp_path: Path) -> None:
    """w:titlePg actif : l'en-tête « first » est affiché ; le « default » ne l'est qu'à partir de la page 2, ce que
    DS3 ne peut pas savoir sans moteur de rendu : lu et signalé."""
    path = _docx_with_extra_header(tmp_path)
    _replace_in_part(path, "word/document.xml", _SECT,
                     _SECT + '<w:headerReference w:type="first" r:id="rIdOld"/><w:titlePg/>')
    doc = read_docx(path)
    assert _OLD_SALARY in _texts(path) and "Employeur : Atlas" in _texts(path)
    flagged = [w for w in doc.warnings if "dépend de la mise en page" in w]
    assert len(flagged) == 1 and "word/header1.xml" in flagged[0] and "word/header2.xml" not in flagged[0]


def test_even_page_header_is_read_only_with_even_and_odd_headers(tmp_path: Path) -> None:
    path = _docx_with_extra_header(tmp_path)
    _replace_in_part(path, "word/document.xml", _SECT, _SECT + '<w:headerReference w:type="even" r:id="rIdOld"/>')
    assert "9999" not in read_docx(path).full_text()  # sans w:evenAndOddHeaders : jamais affiché
    _add_part(path, "word/settings.xml", f"<w:settings {_W_NS}><w:evenAndOddHeaders/></w:settings>")
    doc = read_docx(path)
    assert _OLD_SALARY in _texts(path)
    assert any("dépend de la mise en page" in w and "word/header2.xml" in w for w in doc.warnings)


def test_header_is_inherited_by_the_next_section(tmp_path: Path) -> None:
    """Une section sans référence reprend l'en-tête de la section précédente ; une section qui en déclare un nouveau
    le remplace pour la suite (les deux sont affichés, chacun dans sa section)."""
    path = _docx_with_extra_header(tmp_path)
    first_section = f'<w:p><w:pPr>{_SECT}</w:sectPr></w:pPr><w:r><w:t>Section 1</w:t></w:r></w:p>'
    _replace_in_part(path, "word/document.xml", "<w:body>", "<w:body>" + first_section)
    _replace_in_part(path, "word/document.xml", '<w:headerReference w:type="default" r:id="rIdHeader"/><w:pgSz',
                     '<w:pgSz')  # la section finale n'a pas de référence : elle hérite de « Employeur : Atlas »
    assert _texts(path)[0] == "Employeur : Atlas" and "9999" not in read_docx(path).full_text()
    _replace_in_part(path, "word/document.xml", "<w:pgSz",
                     '<w:headerReference w:type="default" r:id="rIdOld"/><w:pgSz')
    assert {"Employeur : Atlas", _OLD_SALARY} <= set(_texts(path))


def test_active_header_still_read_without_warning(tmp_path: Path) -> None:
    """Témoin : un en-tête « default » actif, document sans première page ni pages paires distinctes."""
    path = write_docx(DocxSpec(header=[P("Employeur : Atlas")], body=[P("Contrat actuel")]), tmp_path / "doc.docx")
    doc = read_docx(path)
    assert _texts(path) == ["Employeur : Atlas", "Contrat actuel"] and doc.warnings == []


# ------------------------------------------------------------ revue DS4 de la PR #121 (2e contre-revue)

_OLD = "Salaire : 9999,000 TND"


def _styles(*styles: str, default_hidden: bool = False) -> str:
    defaults = "<w:docDefaults><w:rPrDefault><w:rPr><w:vanish/></w:rPr></w:rPrDefault></w:docDefaults>" \
        if default_hidden else ""
    return f"<w:styles {_W_NS}>{defaults}{''.join(styles)}</w:styles>"


def _doc_with_body(tmp_path: Path, body_xml: str, styles: str | None = None) -> Path:
    path = write_docx(DocxSpec(body=[P("Contrat actuel")]), tmp_path / "doc.docx")
    _replace_in_part(path, "word/document.xml", "<w:body>", "<w:body>" + body_xml)
    if styles is not None:
        _add_part(path, "word/styles.xml", styles)
    return path


@pytest.mark.parametrize(("body", "styles"), [
    # style de caractère masqué
    (f'<w:p><w:r><w:rPr><w:rStyle w:val="Cache"/></w:rPr><w:t>{_OLD}</w:t></w:r></w:p>',
     _styles('<w:style w:type="character" w:styleId="Cache"><w:rPr><w:vanish/></w:rPr></w:style>')),
    # style de paragraphe qui hérite (w:basedOn) d'un style masqué
    (f'<w:p><w:pPr><w:pStyle w:val="Enfant"/></w:pPr><w:r><w:t>{_OLD}</w:t></w:r></w:p>',
     _styles('<w:style w:type="paragraph" w:styleId="Parent"><w:rPr><w:vanish/></w:rPr></w:style>',
             '<w:style w:type="paragraph" w:styleId="Enfant"><w:basedOn w:val="Parent"/></w:style>')),
    # masquage par défaut du document
    (f'<w:p><w:r><w:t>{_OLD}</w:t></w:r></w:p>', _styles(default_hidden=True)),
])
def test_text_hidden_by_an_inherited_style_is_never_read(tmp_path: Path, body: str, styles: str) -> None:
    doc = read_docx(_doc_with_body(tmp_path, body, styles))
    assert "9999" not in doc.full_text()
    assert any("masqué" in w for w in doc.warnings)


def test_run_can_unhide_text_of_a_hidden_style(tmp_path: Path) -> None:
    """Propriété directe du passage (w:vanish w:val="0") avant le style : le texte est affiché, donc lu."""
    body = ('<w:p><w:pPr><w:pStyle w:val="Cache"/></w:pPr><w:r><w:rPr><w:vanish w:val="0"/></w:rPr>'
            '<w:t>Salaire : 641,013 dinars</w:t></w:r></w:p>')
    styles = _styles('<w:style w:type="paragraph" w:styleId="Cache"><w:rPr><w:vanish/></w:rPr></w:style>')
    assert "641,013" in read_docx(_doc_with_body(tmp_path, body, styles)).full_text()


def test_page_break_inside_a_table_cell_keeps_the_logical_pages(tmp_path: Path) -> None:
    body = ('<w:tbl><w:tblPr/><w:tr><w:tc><w:p><w:r><w:t>Salaire</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r>'
            '<w:t>641,013</w:t><w:br w:type="page"/><w:t>dinars</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
            '<w:p><w:r><w:t>Après le tableau</w:t></w:r></w:p>')
    doc = read_docx(_doc_with_body(tmp_path, body))
    lines = {line.text: line.page for page in doc.pages for line in page.lines}
    assert lines["Salaire  641,013 dinars"] == 1
    assert lines["Après le tableau"] == 2 and lines["Contrat actuel"] == 2
    assert any("saut(s) de page dans une case de tableau" in w for w in doc.warnings)


def test_rows_wrapped_in_a_content_control_are_read_deleted_rows_are_not(tmp_path: Path) -> None:
    body = ('<w:tbl><w:tblPr/>'
            '<w:sdt><w:sdtPr/><w:sdtContent><w:tr><w:tc><w:p><w:r><w:t>Salaire de base</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>641,013</w:t></w:r></w:p></w:tc></w:tr></w:sdtContent></w:sdt>'
            '<w:tr><w:trPr><w:del w:id="1" w:author="RH"/></w:trPr><w:tc><w:p><w:r><w:t>Ancien salaire</w:t></w:r>'
            '</w:p></w:tc><w:tc><w:p><w:r><w:t>9999,000</w:t></w:r></w:p></w:tc></w:tr>'
            '<w:del w:id="2" w:author="RH"><w:tr><w:tc><w:p><w:r><w:t>9999,000</w:t></w:r></w:p></w:tc></w:tr></w:del>'
            '</w:tbl>')
    doc = read_docx(_doc_with_body(tmp_path, body))
    assert "Salaire de base  641,013" in [line.text for page in doc.pages for line in page.lines]
    assert "9999" not in doc.full_text()


def test_layout_dependent_header_lines_are_never_auto_selectable(tmp_path: Path) -> None:
    """Réserve DS4 : un en-tête dont l'affichage dépend de la mise en page est lu, signalé, et ses lignes ont une
    confiance sous le seuil 0,90 de DS1 : une valeur lue là n'est jamais choisie automatiquement."""
    path = _docx_with_extra_header(tmp_path)
    _replace_in_part(path, "word/document.xml", _SECT,
                     _SECT + '<w:headerReference w:type="first" r:id="rIdOld"/><w:titlePg/>')
    doc = read_docx(path)
    confidence = {line.text: line.confidence for page in doc.pages for line in page.lines}
    assert confidence["Employeur : Atlas"] < 0.90  # en-tête « default » affiché seulement à partir de la page 2
    assert confidence[_OLD] == 1.0 and confidence["Contrat actuel"] == 1.0


def test_text_hidden_by_the_implicit_default_paragraph_style_is_never_read(tmp_path: Path) -> None:
    """Revue DS4 de la PR #121 (3e contre-revue) : style de paragraphe par défaut (w:default="1") masqué, paragraphe
    sans w:pStyle. Le salaire masqué n'est pas lu ; le passage rendu visible par w:vanish w:val="0" l'est."""
    body = ('<w:p><w:r><w:t>Salaire : 9999,000 TND</w:t></w:r></w:p>'
            '<w:p><w:r><w:rPr><w:vanish w:val="0"/></w:rPr><w:t>Salaire : 641,013 TND</w:t></w:r></w:p>')
    styles = _styles('<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:rPr><w:vanish/></w:rPr>'
                     '</w:style>')
    doc = read_docx(_doc_with_body(tmp_path, body, styles))
    texts = [line.text for page in doc.pages for line in page.lines]
    assert "9999" not in doc.full_text()
    assert "Salaire : 641,013 TND" in texts
    assert any("masqué" in w for w in doc.warnings)


def test_default_paragraph_style_inherits_through_based_on(tmp_path: Path) -> None:
    body = '<w:p><w:r><w:t>Salaire : 9999,000 TND</w:t></w:r></w:p>'
    styles = _styles('<w:style w:type="paragraph" w:styleId="Base"><w:rPr><w:vanish/></w:rPr></w:style>',
                     '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:basedOn w:val="Base"/>'
                     '</w:style>')
    assert "9999" not in read_docx(_doc_with_body(tmp_path, body, styles)).full_text()


def test_text_hidden_by_the_default_character_style_is_never_read(tmp_path: Path) -> None:
    body = '<w:p><w:r><w:t>Salaire : 9999,000 TND</w:t></w:r></w:p>'
    styles = _styles('<w:style w:type="character" w:default="1" w:styleId="PoliceParDefaut"><w:rPr><w:vanish/>'
                     '</w:rPr></w:style>')
    assert "9999" not in read_docx(_doc_with_body(tmp_path, body, styles)).full_text()


def test_visible_default_styles_keep_the_text(tmp_path: Path) -> None:
    """Témoin : styles par défaut sans masquage, le texte est lu sans avertissement de masquage."""
    body = '<w:p><w:r><w:t>Salaire : 641,013 TND</w:t></w:r></w:p>'
    styles = _styles('<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:rPr><w:b/></w:rPr></w:style>')
    doc = read_docx(_doc_with_body(tmp_path, body, styles))
    assert "641,013" in doc.full_text() and not any("masqué" in w for w in doc.warnings)
