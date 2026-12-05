"""Sprint 4 tests: real reference_date filtering, temporal applicability, 8 mandatory metadata, and temporal_accuracy."""

from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from src.legal_retrieval.contract.get_article import get_article
from src.legal_retrieval.contract.handler import _demo, handle, validation_errors
from src.legal_retrieval.contract.results import to_result
from src.legal_retrieval.contract.temporal import (
    evaluate_temporal_applicability,
    is_structural_doc,
)
from src.legal_retrieval.corpus.normalize import normalize_arabic
from src.legal_retrieval.corpus.store import CorpusStore, load_store
from src.legal_retrieval.evaluation.metrics import evaluate, temporal_accuracy

V0 = "legal_retrieval.v0"
_REPO_ROOT = Path(__file__).resolve().parents[3]
_COMMON = _REPO_ROOT / "src" / "shared" / "schemas" / "common.v0.schema.json"
_COMMITTED = _REPO_ROOT / "data" / "processed" / "legal_corpus"
_COMMITTED_ARTICLES = _COMMITTED / "legal_articles.jsonl"

MANDATORY_8_METADATA = (
    "source_id",
    "source_type",
    "official_reference",
    "publication_date",
    "effective_from",
    "status",
    "sector",
    "language",
)


def _article(
    article_id: str,
    *,
    source_id: str = "CCS-BTP",
    article_number: int | None = 1,
    article_label: str = "الفصل 1",
    text: str = "نص تجريبي لمنحة النقل في قطاع البناء.",
    effective_from: str | None = "1975-01-16",
    effective_to: str | None = None,
    status: str = "en_vigueur",
    sector: str | None = "btp",
    doc_kind: str = "article",
    citable: bool = True,
    language: str | None = "ar",
    modified: bool = False,
    amended_by: str | None = None,
    effective_from_origin: str | None = "convention",
) -> dict[str, Any]:
    return {
        "article_id": article_id,
        "source_id": source_id,
        "article_number": article_number,
        "article_label": article_label,
        "text": text,
        "text_normalized": normalize_arabic(text),
        "hierarchy_path": f"{source_id} > {article_label}",
        "page_start": 1,
        "version": int(article_id.rsplit("-v", 1)[1]) if "-v" in article_id else 1,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "status": status,
        "sector": sector,
        "language": language,
        "doc_kind": doc_kind,
        "citable": citable,
        "modified": modified,
        "amended_by": amended_by,
        "previous_version_available": True,
        "effective_from_origin": effective_from_origin,
    }


def _write_synthetic_corpus(
    folder: Path,
    sources: list[dict[str, Any]],
    articles: list[dict[str, Any]],
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "legal_sources.json").write_text(
        json.dumps(sources, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    lines = [json.dumps(a, ensure_ascii=False) for a in articles]
    (folder / "legal_articles.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return folder


@pytest.fixture
def temporal_corpus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CorpusStore:
    """Synthetic live corpus with dated versions, avenant start dates, effective_to, and unknown dates."""
    sources: list[dict[str, Any]] = [
        {
            "source_id": "CCS-BTP",
            "title_ar": "الاتفاقية المشتركة القطاعية للبناء والأشغال العامة",
            "source_type": "convention_sectorielle",
            "sector": "btp",
            "language": "ar",
            "official_reference": "الرائد الرسمي عدد 21 لسنة 1975",
            "publication_date": "1975-03-28",
            "effective_date": "1975-01-16",
            "file_name": "btp.json",
        },
        {
            "source_id": "CCS-MINIMAL",
            "title_ar": "اتفاقية بدون مرجع رسمي",
            "source_type": None,
            "sector": "btp",
            "language": None,
            "official_reference": None,
            "publication_date": None,
            "effective_date": None,
            "file_name": "minimal.json",
        },
    ]
    articles = [
        # Single version added by avenant on 2015-05-01
        _article(
            "CCS-BTP-ART-42-v1",
            article_number=42,
            article_label="الفصل 42 (جديد)",
            text="تسند منحة الخطر الخاصة بالعمل على السقالات.",
            effective_from="2015-05-01",
            effective_to=None,
            status="en_vigueur",
            modified=True,
            amended_by="CCS-BTP-AVENANT-7",
            effective_from_origin="avenant:7",
        ),
        # Single version with known effective_from and effective_to (repealed on 2010-01-01)
        _article(
            "CCS-BTP-ART-30-v1",
            article_number=30,
            article_label="الفصل 30",
            text="تصرف منحة العدة القديمة سنويا للعمال.",
            effective_from="1975-01-16",
            effective_to="2010-01-01",
            status="abroge",
            amended_by="CCS-BTP-AVENANT-6",
            effective_from_origin="convention",
        ),
        # Multi-version article: v1 valid [1975-01-16, 2021-12-01), v2 valid [2021-12-01, inf)
        _article(
            "CCS-BTP-ART-50-v1",
            article_number=50,
            article_label="الفصل 50",
            text="تصرف منحة النقل بمبلغ قديم لكل عامل.",
            effective_from="1975-01-16",
            effective_to="2021-12-01",
            status="modifie",
            amended_by="CCS-BTP-AVENANT-8",
            effective_from_origin="convention",
        ),
        _article(
            "CCS-BTP-ART-50-v2",
            article_number=50,
            article_label="الفصل 50 (جديد)",
            text="تصرف منحة النقل بمبلغ محين لكل عامل.",
            effective_from="2021-12-01",
            effective_to=None,
            status="en_vigueur",
            modified=True,
            amended_by="CCS-BTP-AVENANT-8",
            effective_from_origin="avenant:8",
        ),
        # Abrogated article WITHOUT effective_to (missing repeal date must remain visible)
        _article(
            "CCS-BTP-ART-39-v1",
            article_number=39,
            article_label="الفصل 39",
            text="الفصول 38-39-40-41 : (ألغيت بمقتضى الملحق التعديلي عدد 5).",
            effective_from="1975-01-16",
            effective_to=None,
            status="abroge",
            amended_by="CCS-BTP-AVENANT-5",
            effective_from_origin="convention",
        ),
        # en_vigueur article WITHOUT effective_from (missing start date must remain visible)
        _article(
            "CCS-MINIMAL-ART-10-v1",
            source_id="CCS-MINIMAL",
            article_number=10,
            article_label="الفصل 10",
            text="يتمتع العامل بمنحة السكن الاستثنائية.",
            effective_from=None,
            effective_to=None,
            status="en_vigueur",
            language=None,
            effective_from_origin=None,
        ),
        # Structural annexe with status="inconnu"
        _article(
            "CCS-BTP-ANX-1-v1",
            article_number=None,
            article_label="الملحق عدد 1",
            text="ملحق جدول التصنيف المهني في البناء.",
            effective_from="1975-01-16",
            effective_to=None,
            status="inconnu",
            doc_kind="annexe",
            effective_from_origin="convention",
        ),
    ]
    folder = _write_synthetic_corpus(tmp_path / "corpus", sources, articles)
    monkeypatch.setenv("DS2_CORPUS_DIR", str(folder))
    store = load_store()
    assert store is not None
    return store


def _ask(query: str, **extra: Any) -> dict[str, Any]:
    return handle({"contract_version": V0, "request_id": "t-temp", "query": query, **extra})


# --- 1. Pure unit tests for evaluate_temporal_applicability --------------------

def test_evaluate_before_on_and_after_effective_from() -> None:
    art = _article("CCS-BTP-ART-42-v1", effective_from="2015-05-01", status="en_vigueur")

    before = evaluate_temporal_applicability(art, None, "2015-04-30")
    assert before.applicable_at_reference_date is False
    assert before.temporal_status == "not_yet_in_force"
    assert before.temporal_uncertainty is False

    exact = evaluate_temporal_applicability(art, None, date(2015, 5, 1))
    assert exact.applicable_at_reference_date is True
    assert exact.temporal_status == "in_force"
    assert exact.temporal_uncertainty is False

    after = evaluate_temporal_applicability(art, None, "2024-01-15")
    assert after.applicable_at_reference_date is True
    assert after.temporal_status == "in_force"
    assert after.temporal_uncertainty is False


def test_evaluate_before_on_and_after_effective_to() -> None:
    art = _article(
        "CCS-BTP-ART-50-v1",
        effective_from="1975-01-16",
        effective_to="2021-12-01",
        status="modifie",
    )

    during = evaluate_temporal_applicability(art, None, "2021-11-30")
    assert during.applicable_at_reference_date is True
    assert during.temporal_status == "in_force"
    assert during.temporal_uncertainty is False

    at_end = evaluate_temporal_applicability(art, None, "2021-12-01")
    assert at_end.applicable_at_reference_date is False
    assert at_end.temporal_status == "superseded_or_repealed"
    assert at_end.temporal_uncertainty is False

    after_end = evaluate_temporal_applicability(art, None, "2024-01-15")
    assert after_end.applicable_at_reference_date is False
    assert after_end.temporal_status == "superseded_or_repealed"


def test_evaluate_abrogated_without_effective_to_never_invents_date() -> None:
    art = _article(
        "CCS-BTP-ART-39-v1",
        effective_from="1975-01-16",
        effective_to=None,
        status="abroge",
    )

    before_start = evaluate_temporal_applicability(art, None, "1970-01-01")
    assert before_start.applicable_at_reference_date is False
    assert before_start.temporal_status == "not_yet_in_force"

    after_start = evaluate_temporal_applicability(art, None, "1990-06-01")
    assert after_start.applicable_at_reference_date is False
    assert after_start.temporal_status == "abrogated_date_unknown"
    assert after_start.temporal_uncertainty is True

    undated = evaluate_temporal_applicability(art, None, None)
    assert undated.applicable_at_reference_date is False
    assert undated.temporal_status == "abrogated_date_unknown"
    assert undated.temporal_uncertainty is True


def test_evaluate_en_vigueur_without_effective_from_marks_uncertainty() -> None:
    art = _article("CCS-MINIMAL-ART-10-v1", effective_from=None, effective_to=None, status="en_vigueur")

    dated = evaluate_temporal_applicability(art, None, "2020-01-01")
    assert dated.applicable_at_reference_date is False
    assert dated.temporal_status == "effective_date_unknown"
    assert dated.temporal_uncertainty is True

    undated = evaluate_temporal_applicability(art, None, None)
    assert undated.applicable_at_reference_date is True
    assert undated.temporal_status == "effective_date_unknown"
    assert undated.temporal_uncertainty is True


def test_evaluate_override_origin_and_structural_elements() -> None:
    override_art = _article(
        "CCS-CLERCS-AVOCATS-ART-1-v1",
        effective_from="2014-05-01",
        effective_from_origin="override:hypothese:D84",
        status="en_vigueur",
    )
    res = evaluate_temporal_applicability(override_art, None, "2020-01-01")
    assert res.applicable_at_reference_date is True
    assert res.temporal_status == "in_force"
    assert res.temporal_uncertainty is True  # override hypothesis stays visible

    for kind in ("annexe", "section", "pointeur"):
        structural = _article("CCS-BTP-ANX-1-v1", doc_kind=kind, status="inconnu", effective_from="1975-01-16")
        assert is_structural_doc(structural) is True
        after = evaluate_temporal_applicability(structural, None, "2020-01-01")
        assert after.applicable_at_reference_date is False
        assert after.temporal_status == "status_unknown"
        assert after.temporal_uncertainty is True
        before = evaluate_temporal_applicability(structural, None, "1970-01-01")
        assert before.temporal_status == "not_yet_in_force"


# --- 2. Search filtering with reference_date -----------------------------------

def test_search_before_vs_after_avenant_effective_from(temporal_corpus: CorpusStore) -> None:
    # Topic query for article 42 (effective_from = 2015-05-01)
    before = _ask("منحة الخطر الخاصة بالعمل على السقالات", sector="btp", reference_date="2010-01-01")
    assert before["status"] == "refus"
    assert before["refus"]["code"] == "SOURCE_MANQUANTE"

    # Article number query before effective_from is also filtered out
    before_num = _ask("الفصل 42", sector="btp", reference_date="2015-04-30")
    assert before_num["status"] == "refus"
    assert before_num["refus"]["code"] == "SOURCE_MANQUANTE"

    # On/after effective_from: returned and applicable
    after = _ask("منحة الخطر الخاصة بالعمل على السقالات", sector="btp", reference_date="2015-05-01")
    assert after["status"] == "ok"
    [hit] = [r for r in after["results"] if r["article_id"] == "CCS-BTP-ART-42-v1"]
    assert hit["applicable_at_reference_date"] is True
    assert hit["temporal_status"] == "in_force"
    assert validation_errors(after, "search_response") == []


def test_search_before_vs_after_effective_to_single_and_multiversion(
    temporal_corpus: CorpusStore,
) -> None:
    # Single-version article 30: valid [1975-01-16, 2010-01-01)
    during = _ask("منحة العدة القديمة", sector="btp", reference_date="2005-06-01")
    assert during["status"] == "ok"
    [hit] = [r for r in during["results"] if r["article_id"] == "CCS-BTP-ART-30-v1"]
    assert hit["applicable_at_reference_date"] is True
    assert hit["temporal_status"] == "in_force"

    after = _ask("منحة العدة القديمة", sector="btp", reference_date="2010-01-01")
    assert after["status"] == "refus"
    assert after["refus"]["code"] == "SOURCE_MANQUANTE"

    # Multi-version article 50: v1 [1975-01-16, 2021-12-01), v2 [2021-12-01, None)
    resp_2020 = _ask("منحة النقل", sector="btp", reference_date="2020-01-01")
    assert resp_2020["status"] == "ok"
    by_id_2020 = {r["article_id"]: r for r in resp_2020["results"] if r["version_group"] == "CCS-BTP-ART-50"}
    assert set(by_id_2020) == {"CCS-BTP-ART-50-v1", "CCS-BTP-ART-50-v2"}  # D17 all versions
    assert by_id_2020["CCS-BTP-ART-50-v1"]["applicable_at_reference_date"] is True
    assert by_id_2020["CCS-BTP-ART-50-v1"]["temporal_status"] == "in_force"
    assert by_id_2020["CCS-BTP-ART-50-v2"]["applicable_at_reference_date"] is False
    assert by_id_2020["CCS-BTP-ART-50-v2"]["temporal_status"] == "not_yet_in_force"

    resp_2024 = _ask("منحة النقل", sector="btp", reference_date="2024-01-15")
    assert resp_2024["status"] == "ok"
    by_id_2024 = {r["article_id"]: r for r in resp_2024["results"] if r["version_group"] == "CCS-BTP-ART-50"}
    assert by_id_2024["CCS-BTP-ART-50-v2"]["applicable_at_reference_date"] is True
    assert by_id_2024["CCS-BTP-ART-50-v2"]["temporal_status"] == "in_force"
    assert by_id_2024["CCS-BTP-ART-50-v1"]["applicable_at_reference_date"] is False
    assert by_id_2024["CCS-BTP-ART-50-v1"]["temporal_status"] == "superseded_or_repealed"

    # Before v1's effective_from: both versions not_yet_in_force -> excluded
    resp_1970 = _ask("منحة النقل", sector="btp", reference_date="1970-01-01")
    assert resp_1970["status"] == "refus"
    assert resp_1970["refus"]["code"] == "SOURCE_MANQUANTE"


def test_search_keeps_uncertain_dates_traceable(temporal_corpus: CorpusStore) -> None:
    # Abrogated article 39 without effective_to: traceable after 1975, excluded before 1975
    after = _ask("الفصل 39", sector="btp", reference_date="1990-01-01")
    assert after["status"] == "ok"
    [art39] = [r for r in after["results"] if r["article_id"] == "CCS-BTP-ART-39-v1"]
    assert art39["effective_to"] is None
    assert art39["applicable_at_reference_date"] is False
    assert art39["temporal_status"] == "abrogated_date_unknown"
    assert art39["temporal_uncertainty"] is True

    before = _ask("الفصل 39", sector="btp", reference_date="1970-01-01")
    assert before["status"] == "refus"

    # Undated en_vigueur article 10: traceable with effective_date_unknown
    undated_resp = _ask("منحة السكن الاستثنائية", sector="btp", reference_date="2020-01-01")
    assert undated_resp["status"] == "ok"
    [art10] = [r for r in undated_resp["results"] if r["article_id"] == "CCS-MINIMAL-ART-10-v1"]
    assert art10["effective_from"] is None
    assert art10["applicable_at_reference_date"] is False
    assert art10["temporal_status"] == "effective_date_unknown"
    assert art10["temporal_uncertainty"] is True


# --- 3. 8 mandatory metadata + JSON schema validation --------------------------

def test_to_result_exposes_8_mandatory_metadata_and_never_invents_missing_values(
    temporal_corpus: CorpusStore,
) -> None:
    # Complete source (CCS-BTP)
    resp = _ask("منحة الخطر الخاصة بالعمل على السقالات", sector="btp", reference_date="2024-01-15")
    assert resp["status"] == "ok"
    assert validation_errors(resp, "search_response") == []
    if _COMMON.exists():
        common = json.loads(_COMMON.read_text(encoding="utf-8"))
        assert list(Draft202012Validator(common).iter_errors(resp)) == []

    [hit] = [r for r in resp["results"] if r["article_id"] == "CCS-BTP-ART-42-v1"]
    for key in MANDATORY_8_METADATA:
        assert key in hit
    assert hit["source_type"] == "convention_sectorielle"
    assert hit["official_reference"] == "الرائد الرسمي عدد 21 لسنة 1975"
    assert hit["publication_date"] == "1975-03-28"
    assert hit["language"] == "ar"
    assert hit["is_structural"] is False

    # Minimal source (CCS-MINIMAL): missing values stay None, never invented
    resp_min = _ask("منحة السكن الاستثنائية", sector="btp", reference_date="2024-01-15")
    assert validation_errors(resp_min, "search_response") == []
    [minimal] = [r for r in resp_min["results"] if r["article_id"] == "CCS-MINIMAL-ART-10-v1"]
    for key in MANDATORY_8_METADATA:
        assert key in minimal
    assert minimal["source_type"] is None
    assert minimal["official_reference"] is None
    assert minimal["publication_date"] is None
    assert minimal["language"] is None
    assert minimal["effective_from"] is None


@pytest.mark.parametrize("bad_fields", [
    {"source_type": 123},
    {"official_reference": 456},
    {"publication_date": "28/03/1975"},
    {"language": 42},
    {"temporal_status": "invented_status"},
    {"temporal_uncertainty": "yes"},
    {"is_structural": "false"},
])
def test_schema_enforces_types_for_new_optional_fields(bad_fields: dict[str, Any]) -> None:
    response = copy.deepcopy(_demo()["response"])
    response["results"][0].update(bad_fields)
    assert validation_errors(response, "search_response") != []


# --- 4. get_article with reference_date ----------------------------------------

def test_get_article_evaluates_reference_date_without_hiding_article(
    temporal_corpus: CorpusStore,
) -> None:
    # Before effective_from: get_article still returns the article, flagged not_yet_in_force
    before = get_article({
        "contract_version": V0,
        "request_id": "ga-1",
        "article_id": "CCS-BTP-ART-42",
        "reference_date": "2010-01-01",
    })
    assert before["status"] == "ok"
    assert validation_errors(before, "search_response") == []
    [res_before] = before["results"]
    assert res_before["applicable_at_reference_date"] is False
    assert res_before["temporal_status"] == "not_yet_in_force"
    for key in MANDATORY_8_METADATA:
        assert key in res_before

    # After effective_from: applicable
    after = get_article({
        "contract_version": V0,
        "request_id": "ga-2",
        "article_id": "CCS-BTP-ART-42",
        "reference_date": "2020-01-01",
    })
    assert after["status"] == "ok"
    [res_after] = after["results"]
    assert res_after["applicable_at_reference_date"] is True
    assert res_after["temporal_status"] == "in_force"

    # Multi-version article via source_id + article at two dates
    ga_2020 = get_article({
        "contract_version": V0,
        "source_id": "CCS-BTP",
        "article": "50",
        "reference_date": "2020-01-01",
    })
    assert validation_errors(ga_2020, "search_response") == []
    by_id = {r["article_id"]: r for r in ga_2020["results"]}
    assert by_id["CCS-BTP-ART-50-v1"]["applicable_at_reference_date"] is True
    assert by_id["CCS-BTP-ART-50-v2"]["applicable_at_reference_date"] is False

    ga_2024 = get_article({
        "contract_version": V0,
        "source_id": "CCS-BTP",
        "article": "50",
        "reference_date": "2024-01-15",
    })
    by_id_24 = {r["article_id"]: r for r in ga_2024["results"]}
    assert by_id_24["CCS-BTP-ART-50-v1"]["applicable_at_reference_date"] is False
    assert by_id_24["CCS-BTP-ART-50-v2"]["applicable_at_reference_date"] is True


# --- 5. Committed corpus doctrinal invariants (ART-38/39/40/41/55 & 388 inconnu)

@pytest.mark.skipif(not _COMMITTED_ARTICLES.exists(), reason="corpus not committed")
@pytest.mark.parametrize("article_id", [
    "CCS-BTP-ART-38",
    "CCS-BTP-ART-39",
    "CCS-BTP-ART-40",
    "CCS-BTP-ART-41",
    "CCS-CONSTRUCTION-METALLIQUE-ART-55",
])
def test_committed_abrogated_articles_never_invent_effective_to(
    monkeypatch: pytest.MonkeyPatch,
    article_id: str,
) -> None:
    monkeypatch.setenv("DS2_CORPUS_DIR", str(_COMMITTED))
    resp = get_article({
        "contract_version": V0,
        "article_id": article_id,
        "reference_date": "2024-01-15",
    })
    assert resp["status"] == "ok" and resp["mode"] == "live"
    assert validation_errors(resp, "search_response") == []
    [res] = resp["results"]
    assert res["status"] == "abroge"
    assert res["effective_to"] is None
    assert res["applicable_at_reference_date"] is False
    assert res["temporal_status"] == "abrogated_date_unknown"
    assert res["temporal_uncertainty"] is True
    for key in MANDATORY_8_METADATA:
        assert key in res

    # Before original convention signature (1970): proven not_yet_in_force
    resp_1970 = get_article({
        "contract_version": V0,
        "article_id": article_id,
        "reference_date": "1970-01-01",
    })
    assert resp_1970["results"][0]["temporal_status"] == "not_yet_in_force"
    assert resp_1970["results"][0]["applicable_at_reference_date"] is False


@pytest.mark.skipif(not _COMMITTED_ARTICLES.exists(), reason="corpus not committed")
def test_committed_corpus_168_abrogated_and_388_structural_inconnu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DS2_CORPUS_DIR", str(_COMMITTED))
    store = load_store()
    assert store is not None

    abrogated = [a for grp in store.groups.values() for a in grp if a["status"] == "abroge"]
    assert len(abrogated) == 168
    for art in abrogated:
        assert art.get("effective_to") is None
        res = to_result(art, store, score=1.0, reference_date="2024-01-15")
        assert res["effective_to"] is None
        assert res["temporal_status"] == "abrogated_date_unknown"
        assert res["temporal_uncertainty"] is True
        assert res["applicable_at_reference_date"] is False

    inconnu = [a for grp in store.groups.values() for a in grp if a["status"] == "inconnu"]
    assert len(inconnu) == 388
    for art in inconnu:
        assert art["doc_kind"] in {"annexe", "section", "pointeur"}
        res = to_result(art, store, score=1.0, reference_date="2024-01-15")
        assert res["status"] == "inconnu"  # never invented
        assert res["is_structural"] is True
        assert res["temporal_status"] == "status_unknown"
        assert res["temporal_uncertainty"] is True
        assert res["applicable_at_reference_date"] is False


# --- 6. temporal_accuracy metric in evaluation/metrics.py ----------------------

def test_temporal_accuracy_reports_waiting_note_without_dated_questions(
    temporal_corpus: CorpusStore,
) -> None:
    golden = {
        "golden_set_version": "test-undated",
        "questions": [
            {
                "id": "U1",
                "kind": "sujet",
                "question": "منحة النقل",
                "sector": "btp",
                "reference_date": None,
                "expected": ["CCS-BTP-ART-50"],
                "status": "complet",
                "note": "",
            },
        ],
    }
    report = evaluate(golden, temporal_corpus)
    assert report["summary"]["temporal_accuracy"] == {
        "n": 0,
        "accuracy": None,
        "note": "en attente des questions datées DS4",
    }
    assert report["summary"]["core"]["recall@1"] == 1.0


def test_temporal_accuracy_evaluates_dated_questions(temporal_corpus: CorpusStore) -> None:
    golden = {
        "golden_set_version": "test-dated",
        "questions": [
            {
                "id": "T1",
                "kind": "sujet",
                "question": "منحة الخطر الخاصة بالعمل على السقالات",
                "sector": "btp",
                "reference_date": "2010-01-01",
                "expected": [],
                "expected_temporal": {
                    "expected_status": "refus",
                    "excluded_article_ids": ["CCS-BTP-ART-42-v1"],
                },
                "status": "complet",
                "note": "avant avenant 7",
            },
            {
                "id": "T2",
                "kind": "sujet",
                "question": "منحة الخطر الخاصة بالعمل على السقالات",
                "sector": "btp",
                "reference_date": "2020-01-01",
                "expected": ["CCS-BTP-ART-42"],
                "expected_temporal": {
                    "expected_status": "ok",
                    "applicable_article_ids": ["CCS-BTP-ART-42-v1"],
                    "expected_temporal_status": {"CCS-BTP-ART-42-v1": "in_force"},
                },
                "status": "complet",
                "note": "apres avenant 7",
            },
            {
                "id": "T3",
                "kind": "sujet",
                "question": "منحة النقل",
                "sector": "btp",
                "reference_date": "2020-01-01",
                "expected": ["CCS-BTP-ART-50"],
                "expected_temporal": {
                    "applicable_article_ids": ["CCS-BTP-ART-50-v1"],
                    "excluded_article_ids": ["CCS-BTP-ART-50-v2"],
                    "expected_temporal_status": {
                        "CCS-BTP-ART-50-v1": "in_force",
                        "CCS-BTP-ART-50-v2": "not_yet_in_force",
                    },
                },
                "status": "complet",
                "note": "multi-version avant 2021-12-01",
            },
            {
                "id": "T4",
                "kind": "numero",
                "question": "الفصل 39",
                "sector": "btp",
                "reference_date": "2020-01-01",
                "expected": ["CCS-BTP-ART-39"],
                "expected_temporal": {
                    "excluded_article_ids": ["CCS-BTP-ART-39-v1"],
                    "expected_temporal_status": {"CCS-BTP-ART-39-v1": "abrogated_date_unknown"},
                },
                "status": "complet",
                "note": "abroge sans date d'abrogation",
            },
            {
                "id": "T5",
                "kind": "sujet",
                "question": "منحة العدة القديمة",
                "sector": "btp",
                "reference_date": "2020-01-01",
                "expected": ["CCS-BTP-ART-30"],
                "expected_temporal": {
                    "applicable_article_ids": ["CCS-BTP-ART-30-v1"],  # fails on purpose: repealed in 2010
                },
                "status": "complet",
                "note": "echec volontaire pour verifier le comptage",
            },
        ],
    }
    report = evaluate(golden, temporal_corpus)
    ta = report["summary"]["temporal_accuracy"]
    assert ta["n"] == 5
    assert ta["passed"] == 4
    assert ta["accuracy"] == pytest.approx(0.8)
    assert ta["target"] == 0.90
    assert ta["failed"] == ["T5"]

    # Direct unit test of temporal_accuracy helper with empty rows
    assert temporal_accuracy([]) == {
        "n": 0,
        "accuracy": None,
        "note": "en attente des questions datées DS4",
    }
