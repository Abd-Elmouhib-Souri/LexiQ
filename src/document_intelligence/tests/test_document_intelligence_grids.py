"""Grilles de salaires en live (D114) : lecture du tableau par le code, jeu de référence fictif, service LIVE.

Gemini est remplacé par un « Gemini parfait » qui indique les bonnes lignes (il ne recopie aucun montant : c'est le
code qui lit les montants dans les lignes).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from src.document_intelligence.contract.v2.models import DS3Response
from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR
from src.document_intelligence.evaluation.fictive_grids import (
    GRIDS,
    GRIDS_GOLDEN_FILE,
    GRIDS_SOURCES_FILE,
    build_grids_golden,
)
from src.document_intelligence.evaluation.run_gemini_eval import score_case
from src.document_intelligence.extraction import pipeline
from src.document_intelligence.extraction.grid import (
    GeminiGridOutput,
    amounts_in,
    build_grid_prompt,
    build_grid_response,
    grades_in,
    sector_code,
)
from src.document_intelligence.extraction.normalize import normalize_grid_unit, normalize_long_date
from src.document_intelligence.intermediate import IntermediateDocument
from src.document_intelligence.service import handle_request
from src.document_intelligence.tests.test_document_intelligence_contracts import SequenceClient, _request
from src.document_intelligence.tests.test_document_intelligence_golden import _line_with

GOLDEN: dict[str, Any] = json.loads(GRIDS_GOLDEN_FILE.read_text(encoding="utf-8"))
CASES = {case["id"]: case for case in GOLDEN["cases"]}
OK_CASES = sorted(c for c in CASES if CASES[c]["attendu"]["issue"] != "refus")
META = ("title", "sector", "effective_date", "legal_basis", "unit")
NO_GRID: dict[str, Any] = {"has_grid": False, **{k: {"raw": None, "line_id": None} for k in META}, "rows": []}


def _doc(case_id: str) -> IntermediateDocument:
    case = CASES[case_id]
    return pipeline.read_document(DOCS_DIR / case["requete"]["file_name"], case["doc_id"])


def _perfect(case: dict[str, Any], doc: IntermediateDocument) -> dict[str, Any]:
    printed = case["texte_imprime"]
    raw = {k: ({"raw": printed[k], "line_id": _line_with(doc, printed[k])} if printed.get(k) else
               {"raw": None, "line_id": None}) for k in META}
    seniority = printed.get("seniority_line")
    return {"has_grid": True, **raw, "grades_line_id": _line_with(doc, printed["grades_line"]),
            "seniority_line_id": _line_with(doc, seniority) if seniority else None,
            "rows": [{"category": label, "line_id": _line_with(doc, label)} for label in printed["rows"].values()]}


def _grid(case_id: str, **changes: Any) -> dict[str, Any]:
    case = CASES[case_id]
    doc = _doc(case_id)
    answer = {**_perfect(case, doc), **changes}
    response = build_grid_response(_request(case, None), doc, GeminiGridOutput.model_validate(answer))
    DS3Response.model_validate(response)
    return response


# ------------------------------------------------------------ lecture d'une ligne de grille


@pytest.mark.parametrize(("text", "amounts"), [
    ("Catégorie 1  420,000  428,400  436,800", ["420,000", "428,400", "436,800"]),
    ("الصنف 1  560,000  572,250", ["560,000", "572,250"]),
    ("1  1 275,000  1 291,000", ["1 275,000", "1 291,000"]),  # milliers avec espace, cases séparées
    ("15 1275,000 1291,000", ["1275,000", "1291,000"]),  # OCR : espaces simples, la catégorie n'a pas de décimales
    ("Catégorie 2  495,000  -  524,700", ["495,000", "524,700"]),  # case vide : un montant de moins
    ("Catégorie 3  675.000  690.500", ["675.000", "690.500"]),  # XLSX
    ("٣  ٥٦٠٫٠٠٠  ٥٧٢٫٢٥٠", ["560,000", "572,250"]),  # chiffres arabes
])
def test_amounts_are_read_in_written_order(text: str, amounts: list[str]) -> None:
    assert amounts_in(text) == amounts


@pytest.mark.parametrize(("text", "grades"), [
    ("Échelon  1  2  3  4  5  6", [1, 2, 3, 4, 5, 6]),
    ("الدرجة1  2  3", [1, 2, 3]),
    ("5  4  3  2  1", [5, 4, 3, 2, 1]),  # de droite à gauche : l'ordre écrit est gardé
    ("Catégorie  Échelon 1  Échelon 2", [1, 2]),
    ("Échelon  1  2  4", None),  # pas 1..n
    ("Échelon 1", None),  # un seul échelon
    ("Catégorie 1  420,000  428,400", None),  # une ligne de montants n'est pas une ligne d'échelons
])
def test_grades_are_one_to_n_in_written_order(text: str, grades: list[int] | None) -> None:
    assert grades_in(text) == grades


def test_long_dates_and_units() -> None:
    assert normalize_long_date("1er mai 2024") == "2024-05-01"
    assert normalize_long_date("1 ماي 2010") == "2010-05-01"
    assert normalize_long_date("غرة جانفي 2025") == "2025-01-01"
    assert normalize_long_date("mai 2024") is None
    assert [normalize_grid_unit(u) for u in ("dinars par mois", "الأجر الشهري", "taux horaire", "dinars")] == [
        "TND/mois", "TND/mois", "TND/heure", None]


def test_sector_code_only_from_an_exact_arabic_label() -> None:
    assert sector_code("أعوان مؤسسات الحراسة والسلامة ونقل العملة") == "gardiennage_securite_transport_fonds"
    assert sector_code("حراسة") is None  # un alias ne suffit jamais (D30)
    assert sector_code("Industrie fictive du carton") is None and sector_code(None) is None


# ------------------------------------------------------------ jeu de référence


def test_grids_golden_file_is_up_to_date() -> None:
    assert GOLDEN == json.loads(json.dumps(build_grids_golden(), ensure_ascii=False)), (
        "Relancer : python -m src.document_intelligence.evaluation.fictive_grids"
    )


def test_every_grid_is_registered() -> None:
    registered = GRIDS_SOURCES_FILE.read_text(encoding="utf-8")
    assert all(spec.file_name in registered for spec in GRIDS if spec.case_id != "DS3-G05")
    assert {case["requete"]["operation"] for case in GOLDEN["cases"]} == {"extract_wage_grid"}


@pytest.mark.parametrize("case_id", OK_CASES)
def test_grid_pipeline_gives_the_expected_grid(case_id: str) -> None:
    case = CASES[case_id]
    response = _grid(case_id)
    assert response["status"] == "ok"
    grid, expected = response["result"], case["attendu"]["grid"]
    for name in ("title", "sector_ar", "effective_date", "unit", "legal_basis"):
        assert grid[name] == expected[name], name
    got = {(v["category"], v["grade"]): v["amount"] for v in grid["values"]}
    want = {(int(c), g): a for c, amounts in expected["values"].items() for g, a in enumerate(amounts, start=1)}
    assert got == want
    assert [{"grade": g["grade"], "seniority": g["seniority"]} for g in grid["grades"]] == expected["grades"]
    assert grid["complete"] is (case["attendu"]["issue"] == "ok")
    citations = {c["citation_id"]: c for c in response["citations"]}
    assert grid["citation_id"] in citations and all(v["citation_id"] in citations for v in grid["values"])
    assert score_case(case, response).count() == {"correct": len(score_case(case, response).fields)}


def test_seniority_gives_durations_only_for_ranges() -> None:
    grades = _grid("DS3-G01")["result"]["grades"]
    assert [(g["seniority"], g["duration_years"]) for g in grades] == [
        ("0-1", 1), ("1-3", 2), ("3-5", 2), ("5-7", 2), ("7-9", 2), ("9 +", None)]


def test_empty_cell_returns_no_amount_of_its_category() -> None:
    response = _grid("DS3-G03")
    row = [v for v in response["result"]["values"] if v["category"] == 2]
    assert len(row) == 5 and all(v["amount"] is None and v["unreadable_reason"] == "valeur_incoherente" for v in row)
    assert any("Catégorie 2 : 4 montant(s) lu(s) pour 5 échelons" in w for w in response["warnings"])
    assert any("Date d'effet non lue" in w for w in response["warnings"])
    assert any("Unité des montants non imprimée" in w for w in response["warnings"])


def test_arabic_grid_keeps_grade_one_with_its_amount() -> None:
    values = _grid("DS3-G02")["result"]["values"]
    assert {(v["category"], v["grade"]): v["amount"] for v in values}[(1, 1)] == "560.000"
    assert {(v["category"], v["grade"]): v["amount"] for v in values}[(1, 5)] == "609.000"


def test_payslip_has_no_grid() -> None:
    case = CASES["DS3-G05"]
    doc = _doc("DS3-G05")
    response = build_grid_response(_request(case, None), doc, GeminiGridOutput.model_validate(NO_GRID))
    assert (response["status"], response["ds3_code"]) == ("refus", "NO_TABLE_FOUND")
    assert score_case(case, response).status_ok


# ------------------------------------------------------------ Gemini fautif : le code ne suit pas


def test_wrong_grades_line_gives_no_grid() -> None:
    doc = _doc("DS3-G01")
    response = _grid("DS3-G01", grades_line_id=_line_with(doc, "Catégorie 1"))
    assert (response["status"], response["ds3_code"]) == ("refus", "NO_TABLE_FOUND")


def test_category_not_on_its_cited_line_is_dropped() -> None:
    doc = _doc("DS3-G01")
    rows = [{"category": "Catégorie 1", "line_id": _line_with(doc, "Catégorie 2")},
            {"category": "Catégorie 3", "line_id": _line_with(doc, "Catégorie 3")}]
    response = _grid("DS3-G01", rows=rows)
    assert {v["category"] for v in response["result"]["values"]} == {3}
    assert any("ne figure pas dans la ligne" in w for w in response["warnings"])


def test_duplicate_and_non_numeric_categories_are_dropped() -> None:
    doc = _doc("DS3-G01")
    line = _line_with(doc, "Catégorie 1")
    response = _grid("DS3-G01", rows=[{"category": "Catégorie 1", "line_id": line},
                                      {"category": "Catégorie 1", "line_id": line},
                                      {"category": "Catégorie", "line_id": line}])
    assert {v["category"] for v in response["result"]["values"]} == {1}
    assert any("citée deux fois" in w for w in response["warnings"])
    assert any("pas un numéro de catégorie" in w for w in response["warnings"])


def test_amount_for_an_unexpected_cell_counts_as_an_invention() -> None:
    case = CASES["DS3-G03"]
    response = _grid("DS3-G03")
    response["result"]["values"][5]["amount"] = "495.000"  # catégorie 2, échelon 1 : attendu null
    assert score_case(case, response).fields["cat2_ech1"][0] == "invention"


def test_prompt_never_asks_gemini_for_amounts() -> None:
    prompt = build_grid_prompt(_doc("DS3-G01"))
    assert "Ne recopie aucun montant" in prompt and "[p1_l9] Catégorie 1  420,000" in prompt
    assert "amount" not in GeminiGridOutput.model_json_schema()["$defs"]["_GridRow"]["properties"]


# ------------------------------------------------------------ service LIVE


@pytest.mark.parametrize("case_id", ["DS3-G01", "DS3-G04"])
def test_live_service_reads_a_wage_grid(tmp_path: Path, case_id: str) -> None:
    case = CASES[case_id]
    name = case["requete"]["file_name"]
    folder = tmp_path / "cards" / "case_042" / "documents" / case["doc_id"]
    folder.mkdir(parents=True)
    shutil.copy(DOCS_DIR / name, folder / name)
    request = _request(case, None).model_dump(mode="json")
    request["operation"] = "extract_wage_grid"
    response = handle_request(request, storage_root_dir=tmp_path, client=SequenceClient(_perfect(case, _doc(case_id))))
    DS3Response.model_validate(response)
    assert response["status"] == "ok" and response["mode"] == "live" and response["result"]["complete"] is True
    assert score_case(case, response).count()["correct"] == len(score_case(case, response).fields)


# ------------------------------------------------------------ revue DS5 de la PR #124 : catégorie oubliée


def _without(case_id: str, label: str) -> dict[str, Any]:
    rows = [row for row in _perfect(CASES[case_id], _doc(case_id))["rows"] if row["category"] != label]
    return _grid(case_id, rows=rows)


def test_omitted_middle_category_makes_the_grid_incomplete() -> None:
    response = _without("DS3-G01", "Catégorie 2")
    assert response["status"] == "ok" and response["result"]["complete"] is False
    assert {v["category"] for v in response["result"]["values"]} == {1, 3, 4}  # rien n'est inventé pour la 2
    assert "Catégorie(s) absente(s) de la suite 1 à 4 : 2 ; grille incomplète." in response["warnings"]


def test_omitted_last_category_is_caught_by_its_uncited_line() -> None:
    # 1, 2, 3 forment une suite entière : seule la ligne de la catégorie 4, non citée, montre l'oubli.
    response = _without("DS3-G01", "Catégorie 4")
    assert response["result"]["complete"] is False
    doc = _doc("DS3-G01")
    line = _line_with(doc, "Catégorie 4")
    assert any(w.startswith(f"Ligne(s) {line} : ligne de grille non lue comme catégorie") for w in response["warnings"])


@pytest.mark.parametrize("case_id", ["DS3-G02", "DS3-G04"])
def test_omitted_category_is_caught_in_arabic_and_xlsx_grids(case_id: str) -> None:
    label = CASES[case_id]["texte_imprime"]["rows"]["3"]
    assert _without(case_id, label)["result"]["complete"] is False


def test_complete_grid_has_no_omission_warning() -> None:
    warnings = _grid("DS3-G01")["warnings"]
    assert not [w for w in warnings if "incomplète" in w]


# ------------------------------------------------------------ revues DS1 et DS4 de la PR #124 : devise, oublis


def _edited_grid(case_id: str, edits: dict[str, str], **changes: Any) -> dict[str, Any]:
    """Réponse sur une copie du document où des lignes sont remplacées (ancien texte -> nouveau) ; le Gemini simulé
    est construit sur le document d'origine, puis son texte brut est mis à jour comme dans les reproductions."""
    case = CASES[case_id]
    doc = _doc(case_id)
    answer = {**_perfect(case, doc), **changes}
    doc = doc.model_copy(deep=True)
    for page in doc.pages:
        for i, line in enumerate(page.lines):
            if line.text in edits:
                page.lines[i] = line.model_copy(update={"text": edits[line.text]})
    for key in META:
        raw = answer[key]
        if isinstance(raw, dict) and raw.get("raw"):
            for old, new in edits.items():
                if raw["raw"] in old:
                    raw["raw"] = raw["raw"].replace("dinars", "euros") if "euros" in new else raw["raw"]
    response = build_grid_response(_request(case, None), doc, GeminiGridOutput.model_validate(answer))
    DS3Response.model_validate(response)
    return response


def test_explicit_tnd_unit_gives_tnd() -> None:
    grid = _grid("DS3-G01")["result"]
    assert (grid["unit"], grid["complete"]) == ("TND/mois", True)


def test_grid_in_euros_is_never_returned_in_tnd() -> None:
    """Reproduction d'Achref : « euros par mois » dans la ligne et dans le texte brut de Gemini."""
    response = _edited_grid("DS3-G01", {"Montants en dinars par mois": "Montants en euros par mois"})
    assert response["status"] == "ok"
    grid = response["result"]
    assert grid["unit"] is None and grid["complete"] is False
    assert all(v["amount"] is None and v["unreadable_reason"] == "valeur_incoherente" and v["citation_id"]
               for v in grid["values"])
    assert any(w.startswith("Unité : devise autre que le dinar tunisien") for w in response["warnings"])


def test_grid_unit_without_currency_is_not_tnd_and_not_complete() -> None:
    response = _edited_grid("DS3-G01", {"Montants en dinars par mois": "Montants par mois"},
                            unit={"raw": "par mois", "line_id": "p1_l6"})
    grid = response["result"]
    assert grid["unit"] is None and grid["complete"] is False
    assert grid["values"][0]["amount"] == "420.000"  # montants gardés tels qu'imprimés, cités
    assert any("devise non établie" in w for w in response["warnings"])


def test_arabic_grid_unit_needs_the_dinar_too() -> None:
    assert _grid("DS3-G02")["result"]["unit"] == "TND/mois"  # « الأجر الشهري بالدينار »
    response = _edited_grid("DS3-G02", {"الأجر الشهري بالدينار": "الأجر الشهري"})
    assert response["result"]["unit"] is None and response["result"]["complete"] is False
    response = _edited_grid("DS3-G02", {"الأجر الشهري بالدينار": "الأجر الشهري باليورو"})
    assert response["result"]["unit"] is None
    assert all(v["amount"] is None for v in response["result"]["values"])


def test_category_row_with_a_contradicting_currency_gives_no_amount() -> None:
    """Reproduction de Ghofrane : EUR sur la ligne de la catégorie 1 alors que l'unité est en dinars."""
    row = "Catégorie 1  420,000  428,400  436,800  445,200  453,600  462,000"
    response = _edited_grid("DS3-G01", {row: row + " EUR"})
    grid = response["result"]
    first = [v for v in grid["values"] if v["category"] == 1]
    assert all(v["amount"] is None and v["citation_id"] for v in first) and len(first) == 6
    assert all(v["amount"] for v in grid["values"] if v["category"] != 1)
    assert grid["unit"] == "TND/mois" and grid["complete"] is False
    assert any(w.startswith("Catégorie 1 : devise autre que le dinar tunisien") for w in response["warnings"])


def test_forgotten_last_category_with_an_empty_cell_is_caught() -> None:
    """Reproduction de Ghofrane : la catégorie 4 a cinq montants pour six échelons et Gemini l'oublie."""
    row = "Catégorie 4  540,000  548,400  556,800  565,200  573,600  582,000"
    short = "Catégorie 4  540,000  548,400  556,800  565,200  573,600"
    rows = [r for r in _perfect(CASES["DS3-G01"], _doc("DS3-G01"))["rows"] if r["category"] != "Catégorie 4"]
    response = _edited_grid("DS3-G01", {row: short}, rows=rows)
    grid = response["result"]
    assert grid["complete"] is False
    assert sorted({v["category"] for v in grid["values"]}) == [1, 2, 3]  # rien n'est inventé pour la catégorie 4
    assert any("p1_l12" in w and "catégorie oubliée" in w for w in response["warnings"])


@pytest.mark.parametrize("label", ["Catégorie 4  540,000", "4  540,000", "الصنف 4  540,000"])
def test_forgotten_category_label_with_a_single_amount_is_caught(label: str) -> None:
    row = "Catégorie 4  540,000  548,400  556,800  565,200  573,600  582,000"
    rows = [r for r in _perfect(CASES["DS3-G01"], _doc("DS3-G01"))["rows"] if r["category"] != "Catégorie 4"]
    response = _edited_grid("DS3-G01", {row: label}, rows=rows)
    assert response["result"]["complete"] is False
    assert any("p1_l12" in w and "catégorie oubliée" in w for w in response["warnings"])


def test_deliberately_discontinuous_numbering_invents_nothing() -> None:
    """Catégories imprimées 1, 2 et 4 (pas de 3 dans le document) : rien n'est inventé pour la 3, la grille est
    signalée incomplète."""
    row3 = "Catégorie 3  500,000  508,400  516,800  525,200  533,600  542,000"
    rows = [r for r in _perfect(CASES["DS3-G01"], _doc("DS3-G01"))["rows"] if r["category"] != "Catégorie 3"]
    response = _edited_grid("DS3-G01", {row3: "Note : la catégorie suivante n'existe pas dans ce secteur."},
                            rows=rows)
    grid = response["result"]
    assert sorted({v["category"] for v in grid["values"]}) == [1, 2, 4]
    assert grid["complete"] is False
    assert any("Catégorie(s) absente(s) de la suite 1 à 4 : 3" in w for w in response["warnings"])


def test_missing_unit_or_effective_date_never_gives_a_complete_grid() -> None:
    """Revue DS4 : complete = exploitable automatiquement. Sans unité ou sans date d'effet, complete = false, et les
    citations de la grille restent."""
    for key in ("unit", "effective_date"):
        response = _grid("DS3-G01", **{key: {"raw": None, "line_id": None}})
        grid = response["result"]
        assert grid[key] is None and grid["complete"] is False, key
        assert grid["citation_id"] and all(v["citation_id"] for v in grid["values"]), key
        assert all(v["amount"] for v in grid["values"]), key  # les montants imprimés restent lisibles


def test_grid_in_millimes_is_never_returned_in_tnd() -> None:
    """Revue DS1 de la PR #120, appliquée aux grilles : des montants en millimes ne sont jamais rendus en TND."""
    response = _edited_grid("DS3-G01", {"Montants en dinars par mois": "Montants en millimes par mois"},
                            unit={"raw": "millimes par mois", "line_id": "p1_l6"})
    grid = response["result"]
    assert grid["unit"] is None and grid["complete"] is False
    assert all(v["amount"] is None and v["citation_id"] for v in grid["values"])
    assert any(w.startswith("Unité : millimes (sous-unité du dinar)") for w in response["warnings"])


def test_category_row_in_millimes_gives_no_amount() -> None:
    row = "Catégorie 2  460,000  468,400  476,800  485,200  493,600  502,000"
    response = _edited_grid("DS3-G01", {row: row + " مليم"})
    second = [v for v in response["result"]["values"] if v["category"] == 2]
    assert all(v["amount"] is None and v["citation_id"] for v in second)
    assert any(w.startswith("Catégorie 2 : millimes") for w in response["warnings"])


def test_arabic_grid_in_millimes_is_never_returned_in_tnd() -> None:
    """Revue DS1 de la PR #124 : grille arabe dont l'unité est en millimes (« بالمليم »)."""
    response = _edited_grid("DS3-G02", {"الأجر الشهري بالدينار": "الأجر الشهري بالمليم"})
    grid = response["result"]
    assert grid["unit"] is None and grid["complete"] is False
    assert all(v["amount"] is None and v["citation_id"] for v in grid["values"])
    assert any(w.startswith("Unité : millimes (sous-unité du dinar)") for w in response["warnings"])


# ------------------------------------------------------------ revue DS5 de la PR #124 : espaces insécables

NBSP_FORMS = [" ", " ", " "]


@pytest.mark.parametrize("space", NBSP_FORMS)
@pytest.mark.parametrize("between", [" ", "  "])
def test_non_breaking_thousands_separator_keeps_the_whole_amount(space: str, between: str) -> None:
    text = f"Catégorie 1{between}1{space}275,000{between}1{space}291,000"
    assert [a.replace(space, " ") for a in amounts_in(text)] == ["1 275,000", "1 291,000"]


def test_ordinary_single_space_still_separates_two_amounts() -> None:
    assert amounts_in("Catégorie 1 344,500 346,700") == ["344,500", "346,700"]


@pytest.mark.parametrize("space", [" ", " "])
@pytest.mark.parametrize("label", ["Catégorie 1", "الصنف 1"])
def test_non_breaking_thousands_in_a_native_pdf_grid(tmp_path: Path, space: str, label: str) -> None:
    """Reproduction d'Oumaima sur un PDF natif : « 1 275,000 » avec espace insécable n'est jamais lu « 275,000 »."""
    pymupdf = pytest.importorskip("pymupdf")
    from src.document_intelligence.extraction.normalize import normalize_amount
    from src.document_intelligence.reading.pdf_natif import read_pdf

    doc = pymupdf.open()
    doc.new_page().insert_htmlbox(pymupdf.Rect(50, 50, 550, 100),
                                  f"<p>{label} 1{space}275,000 1{space}291,000</p>")
    path = tmp_path / "grille.pdf"
    doc.save(path)
    (line,) = [line.text for page in read_pdf(path).pages for line in page.lines]
    assert [normalize_amount(a) for a in amounts_in(line)] == ["1275.000", "1291.000"]


# ------------------------------------------------------------ revue DS5 de la PR #124 : milliers à espace ordinaire


@pytest.mark.parametrize(("case_id", "row", "edited"), [
    ("DS3-G01", "Catégorie 1  420,000  428,400  436,800  445,200  453,600  462,000",
     "Catégorie 1 1 420,000 1 428,400 1 436,800 1 445,200 1 453,600 1 462,000"),
    ("DS3-G02", "الصنف 1  560,000  572,250  584,500  596,750  609,000",
     "الصنف 1 1 560,000 1 572,250 1 584,500 1 596,750 1 609,000"),
])
def test_thousands_with_an_ordinary_single_space_make_the_row_ambiguous(case_id: str, row: str, edited: str) -> None:
    """Reproduction d'Oumaima : « 1 420,000 » sur une ligne à espaces simples n'est jamais lu 420,000."""
    response = _edited_grid(case_id, {row: edited})
    grid = response["result"]
    first = [v for v in grid["values"] if v["category"] == 1]
    assert first and all(v["amount"] is None and v["unreadable_reason"] == "valeur_incoherente" and v["citation_id"]
                         for v in first)
    assert all(v["amount"] for v in grid["values"] if v["category"] != 1)
    assert grid["complete"] is False
    assert any(w.startswith("Catégorie 1 : ligne") and "ambiguë" in w for w in response["warnings"])


@pytest.mark.parametrize(("text", "ambiguous"), [
    ("Catégorie 1 1 420,000 1 428,400", True), ("1 1 420,000 1 428,400", True), ("الصنف 1 1 560,000", True),
    ("Catégorie 1  1 420,000  1 428,400", False),  # cases à doubles espaces : montants entiers
    ("Catégorie 1 420,000 428,400", False), ("1 420,000 428,400", False),  # le 1 est le numéro de catégorie
    ("Catégorie 12 420,000 428,400", False), ("Catégorie 1 1 420,000 1 428,400", False),
])
def test_only_a_small_number_glued_to_an_amount_is_ambiguous(text: str, ambiguous: bool) -> None:
    from src.document_intelligence.extraction.grid import thousands_ambiguous

    assert thousands_ambiguous(text) is ambiguous


# ------------------------------------------------------------ revue DS4 de la PR #124 (Ghofrane)

UNIT_LINE = "Montants en dinars par mois"


@pytest.mark.parametrize(("printed", "raw"), [
    ("Montants en EUR", "EUR"),  # devise sans périodicité
    ("Montants en millimes", "millimes"),  # millimes sans périodicité
    ("Montants en EUR par mois et par heure", "EUR par mois et par heure"),  # périodicité ambiguë
    ("Montants en dinars cad par mois", "dinars cad par mois"),  # code en minuscules après le dinar (#120)
])
def test_currency_is_checked_even_when_the_unit_is_not_recognised(printed: str, raw: str) -> None:
    response = _edited_grid("DS3-G01", {UNIT_LINE: printed}, unit={"raw": raw, "line_id": "p1_l6"})
    grid = response["result"]
    assert grid["unit"] is None and grid["complete"] is False
    assert grid["values"] and all(v["amount"] is None and v["citation_id"] for v in grid["values"])
    assert any(w.startswith("Unité : ") and "aucun montant rendu" in w for w in response["warnings"])


def test_foreign_currency_in_the_title_blocks_the_amounts_without_a_cited_unit() -> None:
    response = _edited_grid("DS3-G01", {}, unit={"raw": None, "line_id": None})
    assert response["result"]["unit"] is None and response["result"]["values"][0]["amount"]  # témoin : montants gardés
    title = _perfect(CASES["DS3-G01"], _doc("DS3-G01"))["title"]
    doc_title = [line.text for page in _doc("DS3-G01").pages for line in page.lines if line.line_id == title["line_id"]]
    response = _edited_grid("DS3-G01", {doc_title[0]: doc_title[0] + " (EUR)"}, unit={"raw": None, "line_id": None})
    assert all(v["amount"] is None for v in response["result"]["values"])


@pytest.mark.parametrize("empty_row", ["Catégorie 4  —  —  —  —  —  —", "Catégorie 4 — —", "الصنف 4  —  —", "Catégorie 4"])
def test_forgotten_last_category_without_any_readable_amount_is_caught(empty_row: str) -> None:
    """« Catégorie 4 — — » oubliée par Gemini : la grille n'est jamais complète, rien n'est inventé."""
    row = "Catégorie 4  540,000  548,400  556,800  565,200  573,600  582,000"
    rows = [r for r in _perfect(CASES["DS3-G01"], _doc("DS3-G01"))["rows"] if r["category"] != "Catégorie 4"]
    response = _edited_grid("DS3-G01", {row: empty_row}, rows=rows)
    grid = response["result"]
    assert grid["complete"] is False and sorted({v["category"] for v in grid["values"]}) == [1, 2, 3]
    assert any("p1_l12" in w and "catégorie oubliée" in w for w in response["warnings"])


def test_ordinary_lines_are_not_taken_for_an_empty_category_row() -> None:
    from src.document_intelligence.extraction.grid import _looks_like_a_category_row

    for text in ("Catégorie 4 : agents d'exécution", "Catégorie professionnelle", "Article 4 — dispositions",
                 "Échelon 1  Échelon 2"):
        assert not _looks_like_a_category_row(text), text


def test_metadata_lines_are_cited_and_named() -> None:
    response = _grid("DS3-G01")
    grid = response["result"]
    cited = {c["citation_id"] for c in response["citations"]}
    assert all(grid[name] for name in grid["metadata_citations"])  # seulement les métadonnées lues
    assert {"title", "effective_date", "unit"} <= set(grid["metadata_citations"])
    assert set(grid["metadata_citations"].values()) <= cited


@pytest.mark.parametrize(("change", "message"), [
    ({"values": [], "complete": True}, "complète"),
    ({"complete": True, "empty_cell": True}, "complète"),
    ({"duplicate": True}, "même catégorie"),
    ({"effective_date": "2024-02-31"}, "date d'effet invalide"),
])
def test_wage_grid_model_refuses_incoherent_grids(change: dict[str, Any], message: str) -> None:
    from pydantic import ValidationError

    from src.document_intelligence.contract.v2.models import WageGrid

    grid = dict(_grid("DS3-G01")["result"])
    if change.pop("empty_cell", False):
        grid["values"] = [{**grid["values"][0], "amount": None}, *grid["values"][1:]]
    if change.pop("duplicate", False):
        grid["values"] = [*grid["values"], grid["values"][0]]
    grid.update(change)
    with pytest.raises(ValidationError, match=message):
        WageGrid.model_validate(grid)


# ------------------------------------------------------------ revue DS4 de la PR #124 (3e contre-revue)


@pytest.mark.parametrize("change", [{"unit": None}, {"effective_date": None}, {"unit": None, "effective_date": None}])
def test_wage_grid_model_refuses_complete_without_unit_or_date(change: dict[str, Any]) -> None:
    from pydantic import ValidationError

    from src.document_intelligence.contract.v2.models import WageGrid

    grid = {**_grid("DS3-G01")["result"], **change, "complete": True}
    with pytest.raises(ValidationError, match="sans unité ou sans date d'effet"):
        WageGrid.model_validate(grid)
    WageGrid.model_validate({**grid, "complete": False})  # incomplète : acceptée


@pytest.mark.parametrize("printed", ["Montants en EUR", "Montants en millimes", "Montants exprimés en euros"])
def test_currency_declaration_not_located_by_gemini_still_blocks_the_amounts(printed: str) -> None:
    """Reproduction de Ghofrane : « Montants en EUR » imprimé, mais Gemini ne cite pas l'unité."""
    response = _edited_grid("DS3-G01", {UNIT_LINE: printed}, unit={"raw": None, "line_id": None})
    grid = response["result"]
    assert grid["unit"] is None and grid["complete"] is False
    assert grid["values"] and all(v["amount"] is None and v["citation_id"] for v in grid["values"])
    assert any(w.startswith("Unité : ") and "p1_l6" in w and "aucun montant rendu" in w for w in response["warnings"])


def test_dinar_grid_with_unit_not_located_keeps_its_amounts_but_is_incomplete() -> None:
    """Témoin : dinars imprimés, unité non citée par Gemini : montants gardés, unit null, grille incomplète."""
    response = _edited_grid("DS3-G01", {}, unit={"raw": None, "line_id": None})
    grid = response["result"]
    assert grid["unit"] is None and grid["complete"] is False and all(v["amount"] for v in grid["values"])
