"""Legal graph tests (D24 & Sprint 5): 57 sources, normalization, query, and contract `related`."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from src.legal_retrieval.contract.get_article import get_article
from src.legal_retrieval.contract.handler import handle, validation_errors
from src.legal_retrieval.contract.results import to_result
from src.legal_retrieval.corpus.ingest_sections import run
from src.legal_retrieval.corpus.store import DEFAULT_CORPUS_DIR, load_store
from src.legal_retrieval.graph import build as graph_build
from src.legal_retrieval.graph import query as graph_query
from src.legal_retrieval.graph.build import GRAPH_FILE, build_graph, external_text_id
from src.legal_retrieval.graph.query import (
    load_graph,
    related,
    related_ids,
    texts_for_sector,
)


def _section(article: Any, text: str, heading: str = "", **extra: Any) -> dict[str, Any]:
    return {"source_article": article, "source_heading": heading or f"الفصل {article}",
            "title": "", "content_type": None, "content": text, "paragraphs": [text], **extra}


@pytest.fixture
def graph_data(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    history = ("أمضيت بتاريخ 16 جانفي 1975 والمصادقة عليها المؤرخ في 12 مارس 1975.\n"
               "- الملحق التعديلي عدد 5 الممضى بتاريخ 24 سبتمبر 1996 والمصادق عليه "
               "المؤرخ في 16 أكتوبر 1996.")
    btp = {"sections": [
        _section(None, history, "النص",
                 content_type="legal_history_reconstructed_from_page_images"),
        _section("1", "تطبق أحكام الفصل 2 من هذه الاتفاقية."),
        _section("2", "تنسحب أحكام الفصل 166 جديد من مجل الشغل على الممثلين."),
        _section("3", "مقتضيات مجل الشغل وخاصة الفصل 143 منها."),
        _section("4", "كما نص عليه الملحق التعديلي عدد 7 والأمر عدد 501 لسنة 1982."),
        # real BTP form: the Code is named earlier in the article, not after the number
        _section("5", "حسب مجلة الشغل. مع الإشارة إلى أن أحكام الفصل 138 المقصودة لم تعد سارية."),
        _section("6", "نص.\nالفصول 7-8 : (ألغيت بمقتضى الملحق التعديلي عدد 5)"),
        _section("9", "كما ورد بالفصل 5 من الأمر المؤرخ في 8 جانفي 1948."),
    ]}
    cadre = {"sections": [_section("1", "الفصل 2 من الاتفاقية المشتركة الإطارية."),
                          _section("2", "نص الإطارية.")]}
    raw = tmp_path / "raw"
    raw.mkdir()
    for name, data in (("الاتفاقية المشتركة القطاعية للبناء والأشغال العامة.json", btp),
                       ("الاطارية.json", cadre)):
        (raw / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    run(raw, tmp_path / "corpus")
    graph, report = build_graph(tmp_path / "corpus")
    return graph.to_json(), report


def _edges(graph: dict[str, Any], edge_type: str) -> set[tuple[str, str]]:
    return {(e["from"], e["to"]) for e in graph["edges"] if e["type"] == edge_type}


def test_repeal_edges_come_from_the_dated_avenant(graph_data: tuple) -> None:
    graph, _ = graph_data
    assert ("AVENANT:CCS-BTP-AVENANT-5", "ARTICLE:CCS-BTP-ART-7") in _edges(graph, "ABROGE")
    avenant = next(n for n in graph["nodes"] if n["id"] == "AVENANT:CCS-BTP-AVENANT-5")
    assert avenant["known"] and avenant["approved_on"] == "1996-10-16"


def test_internal_and_code_du_travail_citations(graph_data: tuple) -> None:
    cites = _edges(graph_data[0], "CITE")
    assert ("ARTICLE:CCS-BTP-ART-1", "ARTICLE:CCS-BTP-ART-2") in cites
    assert ("ARTICLE:CCS-BTP-ART-2", "EXTERNAL:CODE-TRAVAIL-ART-166") in cites   # "مجل الشغل"
    assert ("ARTICLE:CCS-BTP-ART-3", "EXTERNAL:CODE-TRAVAIL-ART-143") in cites   # "... منها"
    assert ("ARTICLE:CC-CADRE-ART-1", "ARTICLE:CC-CADRE-ART-2") in cites


def test_inferred_citation_is_flagged(graph_data: tuple) -> None:
    """Article 138 does not exist in BTP, the Code is named in the same article."""
    edge = next(e for e in graph_data[0]["edges"]
                if e["to"] == "EXTERNAL:CODE-TRAVAIL-ART-138")
    assert edge["inferred"] is True


def test_cited_avenant_missing_from_history_is_known_false(graph_data: tuple) -> None:
    graph, report = graph_data
    node = next(n for n in graph["nodes"] if n["id"] == "AVENANT:CCS-BTP-AVENANT-7")
    assert node["known"] is False and report["avenants_cites_hors_historique"] == 1
    assert ("ARTICLE:CCS-BTP-ART-4", "EXTERNAL:DECRET-501-1982") in _edges(graph, "CITE")


def test_texts_for_sector_btp_include_the_cadre(graph_data: tuple) -> None:
    """Sources applying to a sector: sectoral convention + framework conventions."""
    rows = {r["source"]: r for r in texts_for_sector(graph_data[0], "btp")}
    assert rows["CCS-BTP"]["scope"] == "secteur" and rows["CCS-BTP"]["articles"]
    assert rows["CC-CADRE"]["scope"] == "tous_secteurs" and rows["CC-CADRE"]["articles"]
    banques_rows = {r["source"]: r for r in texts_for_sector(graph_data[0], "banques")}
    assert "CC-CADRE" in banques_rows and "CCS-BTP" not in banques_rows


def test_related_of_an_article(graph_data: tuple) -> None:
    rel = related(graph_data[0], "CCS-BTP-ART-2")
    assert rel["cite_par"][0]["from"] == "ARTICLE:CCS-BTP-ART-1"
    assert rel["cite"][0]["to"] == "EXTERNAL:CODE-TRAVAIL-ART-166"


@pytest.mark.parametrize(("span", "expected"), [
    ("الامر عدد 501 لسنه 1982", "DECRET-501-1982"), ("القانون عدد 27", "LOI-27"),
    ("القانون عدد 27 بسنه 1966", "LOI-27-1966"),
    ("الامر عدد 503 المؤرخ في 16 مارس 1982", "DECRET-503-1982"),
    ("مجل الشغل", "CODE-TRAVAIL"), ("المرسوم عدد 11", "DECRET-LOI-11"),
    ("من الامر المؤرخ في 8 جانفي 1948", "DECRET-1948-01-08"),  # the day is not a number
    ("نص عام بدون رقم", "TEXTE-EXTERNE"),
])
def test_external_ids(span: str, expected: str) -> None:
    assert external_text_id(span) == expected


def test_article_of_an_external_decree(graph_data: tuple) -> None:
    graph, report = graph_data
    assert ("ARTICLE:CCS-BTP-ART-9", "EXTERNAL:DECRET-1948-01-08-ART-5") in _edges(graph, "CITE")
    assert report["citations_non_resolues"] == []


def test_external_decree_normalization_and_truncated_filtering(tmp_path: Path) -> None:
    """Unifies DECRET-437 / DECRET-437-1981 and drops truncated DECRET-1 / DECRET-5."""
    articles = [
        {
            "article_id": "CCS-BTP-ART-1-v1",
            "source_id": "CCS-BTP",
            "article_label": "الفصل 1",
            "status": "en_vigueur",
            "sector": "btp",
            "text": (
                "عملا بالأمر عدد 437 لسنة 1981 والأمر عدد 437 "
                "وكذلك الأمر عدد 1 والأمر عدد 5 والقانون عدد 8 لسنة 1987 "
                "والأمر عدد 503 المؤرخ في 16 مارس 1982."
            ),
        },
        {
            "article_id": "CCS-BTP-ART-2-v1",
            "source_id": "CCS-BTP",
            "article_label": "الفصل 2",
            "status": "en_vigueur",
            "sector": "btp",
            "text": (
                "يرجع إلى الأمر عدد 437 والفصل 2 من هذه الاتفاقية "
                "والفصل 999 والأمر عدد 777 لسنة 1980."
            ),
        },
        {
            "article_id": "CCS-BTP-ART-3-v1",
            "source_id": "CCS-BTP",
            "article_label": "الفصل 3",
            "status": "en_vigueur",
            "sector": "btp",
            "text": "حسب الأمر عدد 777 لسنة 1985.",
        },
        {
            "article_id": "CCS-BTP-ART-4-v1",
            "source_id": "CCS-BTP",
            "article_label": "الفصل 4",
            "status": "en_vigueur",
            "sector": "btp",
            "text": "حسب الأمر عدد 777 بدون سنة.",
        },
    ]
    (tmp_path / "legal_articles.jsonl").write_text(
        "\n".join(json.dumps(a, ensure_ascii=False) for a in articles) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "avenants.json").write_text(json.dumps([
        {
            "source_id": "CCS-BTP",
            "avenants": [
                {"avenant_id": "CCS-BTP-AVENANT-1", "number": 1,
                 "signed_on": "1980-01-01", "approved_on": "1980-02-01"},
                {"avenant_id": "CCS-BTP-AVENANT-1", "number": 1,
                 "signed_on": "1980-01-01", "approved_on": "1980-02-01"},
                {"avenant_id": "CCS-BTP-AVENANT-1", "number": 1,
                 "signed_on": "1981-01-01", "approved_on": "1981-02-01"},
            ],
        }
    ], ensure_ascii=False), encoding="utf-8")

    graph, report = build_graph(tmp_path)
    data = graph.to_json()
    node_ids = {n["id"] for n in data["nodes"]}
    cites = _edges(data, "CITE")

    assert "EXTERNAL:DECRET-437-1981" in node_ids
    assert "EXTERNAL:DECRET-437" not in node_ids
    assert ("ARTICLE:CCS-BTP-ART-2", "EXTERNAL:DECRET-437-1981") in cites
    assert "EXTERNAL:DECRET-503-1982" in node_ids
    assert "EXTERNAL:LOI-8-1987" in node_ids
    assert "EXTERNAL:DECRET-1" not in node_ids
    assert "EXTERNAL:DECRET-5" not in node_ids
    # Conflicting years (1980 vs 1985) are never guessed for yearless DECRET-777
    assert "EXTERNAL:DECRET-777" in node_ids
    assert report["auto_reference_ignoree"] == 1
    assert report["citation_non_resolue"] == 1
    assert report["avenant_doublon_meme_dates"] == 1
    assert report["avenant_doublon_dates_differentes"] == 1


def test_build_graph_missing_corpus_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        build_graph(tmp_path)


def test_build_and_query_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exercises build.main, load_graph, related_ids (with limit), and query.main."""
    articles = [
        {"article_id": "CCS-BTP-ART-1-v1", "source_id": "CCS-BTP",
         "article_label": "الفصل 1", "status": "en_vigueur", "sector": "btp",
         "text": "طبقا للفصل 2 وللأمر عدد 503 المؤرخ في 16 مارس 1982 والملحق التعديلي عدد 3."},
        {"article_id": "CCS-BTP-ART-2-v1", "source_id": "CCS-BTP",
         "article_label": "الفصل 2", "status": "abroge", "sector": "btp",
         "amended_by": "CCS-BTP-AVENANT-3", "text": "ألغي."},
    ]
    sources = [
        {"source_id": "CCS-BTP", "title_ar": "البناء", "source_type": "convention_sectorielle",
         "sector": "btp", "file_name": "btp.pdf"},
    ]
    (tmp_path / "legal_articles.jsonl").write_text(
        "\n".join(json.dumps(a, ensure_ascii=False) for a in articles) + "\n", encoding="utf-8")
    (tmp_path / "legal_sources.json").write_text(
        json.dumps(sources, ensure_ascii=False), encoding="utf-8")

    # Synthetic corpus without legal_graph.json -> related_ids cleanly returns []
    assert related_ids("CCS-BTP-ART-1", tmp_path) == []

    # Build via CLI main()
    graph_build.main([str(tmp_path)])
    out_build = capsys.readouterr().out
    assert "legal_graph.json" in out_build
    assert (tmp_path / GRAPH_FILE).exists()

    loaded = load_graph(tmp_path)
    assert loaded["graph_version"] == "legal_graph.v0"

    # O(1) related_ids lookup and limit
    rels = related_ids("CCS-BTP-ART-1", tmp_path)
    assert rels == ["CCS-BTP-ART-2", "EXTERNAL:DECRET-503-1982", "AVENANT:CCS-BTP-AVENANT-3"]
    assert related_ids("CCS-BTP-ART-1", tmp_path, limit=2) == [
        "CCS-BTP-ART-2", "EXTERNAL:DECRET-503-1982"]
    assert related_ids("CCS-BTP-ART-2", tmp_path) == [
        "CCS-BTP-ART-1", "AVENANT:CCS-BTP-AVENANT-3"]

    # query.main CLI
    monkeypatch.setenv("DS2_CORPUS_DIR", str(tmp_path))
    graph_query.main(["--sector", "btp", "--article", "CCS-BTP-ART-1"])
    out_query = capsys.readouterr().out
    assert "CCS-BTP" in out_query
    assert "EXTERNAL:DECRET-503-1982" in out_query


def test_related_ids_never_masks_missing_main_corpus_graph(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing legal_graph.json on the default corpus directory must raise FileNotFoundError."""
    monkeypatch.setattr(graph_query, "_DEFAULT_CORPUS_RESOLVED", tmp_path.resolve())
    with pytest.raises(FileNotFoundError):
        related_ids("CCS-BTP-ART-1", tmp_path)


@pytest.mark.skipif(
    not (DEFAULT_CORPUS_DIR / GRAPH_FILE).exists(), reason="committed graph absent")
def test_committed_57_sources_graph_queries_and_contract_related() -> None:
    """Full 57-source graph: texts_for_sector, to_result(), get_article(), and handle()."""
    graph = load_graph(DEFAULT_CORPUS_DIR)
    counts = Counter(n["type"] for n in graph["nodes"])
    assert counts["SOURCE"] == 57
    assert counts["ARTICLE"] >= 3743

    banques = {r["source"]: r for r in texts_for_sector(graph, "banques")}
    assert banques["CCS-BANQUES"]["scope"] == "secteur"
    assert banques["CC-CADRE"]["scope"] == "tous_secteurs"
    assert banques["SMIG-GRILLE"]["scope"] == "tous_secteurs"
    assert "CCS-BTP" not in banques

    agricole = {r["source"]: r for r in texts_for_sector(graph, "cadre_agricole")}
    assert agricole["CC-CADRE-AGRICOLE"]["scope"] == "secteur"

    # to_result() directly populates real graph neighbours
    store = load_store(DEFAULT_CORPUS_DIR)
    assert store is not None
    btp51 = store.find_group("CCS-BTP-ART-51")[0]
    res = to_result(btp51, store)
    assert "CCS-BTP-ART-54" in res["related"]
    assert "EXTERNAL:DECRET-1948-01-08-ART-5" in res["related"]

    # get_article() conforms to v0 JSON Schema with non-empty related
    ga = get_article({"contract_version": "legal_retrieval.v0", "article_id": "CCS-DECHETS-ART-38"})
    assert ga["status"] == "ok"
    assert validation_errors(ga, "search_response") == []
    assert "EXTERNAL:DECRET-503-1982" in ga["results"][0]["related"]
    assert "EXTERNAL:DECRET-691-1986" in ga["results"][0]["related"]

    # handle() search conforms to v0 JSON Schema and returns non-empty related on citing articles
    resp = handle({
        "contract_version": "legal_retrieval.v0",
        "request_id": "sprint5-graph-related",
        "query": "الفصل 51 منحة النقل",
        "sector": "btp",
        "lang": "ar",
        "top_k": 5,
    })
    assert resp["status"] == "ok"
    assert validation_errors(resp, "search_response") == []
    assert any(r["related"] for r in resp["results"])
