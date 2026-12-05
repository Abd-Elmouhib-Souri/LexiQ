"""D27 tests: golden set file is well formed; metrics computed on a synthetic live corpus."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.legal_retrieval.contract.vocabulary import load_vocabulary
from src.legal_retrieval.corpus.ingest_sections import run
from src.legal_retrieval.corpus.store import load_store
from src.legal_retrieval.evaluation import find_candidates
from src.legal_retrieval.evaluation import metrics as metrics_mod
from src.legal_retrieval.evaluation.metrics import (
    RESULTS,
    compare_to_baseline,
    evaluate,
    find_default_baseline,
    format_regression_table,
    latency_stats,
    load_golden,
)

KINDS = {"sujet", "dialecte", "francais", "numero", "hors_perimetre"}


def test_golden_set_is_well_formed() -> None:
    golden = load_golden()
    ids = [q["id"] for q in golden["questions"]]
    assert len(ids) == len(set(ids))  # unique ids
    sectors = {s["code"] for s in load_vocabulary()["sectors"]}
    for q in golden["questions"]:
        assert q["kind"] in KINDS and q["status"] in {"a_completer", "complet"}
        assert q["sector"] is None or q["sector"] in sectors, q["id"]  # D21 codes only
        if q["kind"] == "hors_perimetre":
            assert q["expected"] == [] and q["status"] == "complet"
        if q["status"] == "complet" and q["kind"] != "hors_perimetre":
            assert q["expected"], f"{q['id']} complet sans article attendu"
            assert all("-ART-" in g or "-ANNEXE-" in g for g in q["expected"])
            assert not any(g.endswith(("-v1", "-v2")) for g in q["expected"])  # version_group


def _section(article: str, text: str) -> dict[str, Any]:
    heading = f"الفصل {article}"
    return {"source_article": article, "source_heading": heading, "title": heading,
            "content_type": None, "content": text, "paragraphs": [text]}


@pytest.fixture
def live_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    raw = tmp_path / "raw"
    raw.mkdir()
    digest = {"sections": [_section("1", "يتمتع العامل بعطلة سنوية خالصة الأجر."),
                           _section("2", "تصرف منحة النقل شهريا لكل عامل.")]}
    (raw / "الاتفاقية المشتركة القطاعية للبناء والأشغال العامة.json").write_text(
        json.dumps(digest, ensure_ascii=False), encoding="utf-8")
    run(raw, tmp_path / "corpus")
    monkeypatch.setenv("DS2_CORPUS_DIR", str(tmp_path / "corpus"))
    return load_store()


def _q(i: str, kind: str, question: str, expected: list[str], status: str = "complet") -> dict[str, Any]:
    return {"id": i, "kind": kind, "question": question, "sector": "btp",
            "reference_date": None, "expected": expected, "status": status, "note": ""}


def test_metrics_on_a_synthetic_corpus(live_store: Any) -> None:
    golden = {"golden_set_version": "test", "questions": [
        _q("A", "sujet", "كم يوما من العطلة السنوية؟", ["CCS-BTP-ART-1"]),
        _q("B", "numero", "الفصل 2", ["CCS-BTP-ART-2"]),
        _q("C", "sujet", "منحة النقل", ["CCS-BTP-ART-99"]),  # wrong on purpose: missed
        _q("H", "hors_perimetre", "ما هي عاصمة فرنسا؟", []),
        _q("X", "sujet", "سؤال", [], status="a_completer"),
    ]}
    report = evaluate(golden, live_store)
    s = report["summary"]
    assert report["skipped_a_completer"] == ["X"]
    assert s["core"]["n"] == 3 and s["core"]["recall@1"] == pytest.approx(2 / 3)
    assert s["missed@10"] == ["C"] and s["abstention"] == 1.0
    rows = {r["id"]: r for r in report["rows"]}
    assert rows["B"]["article_number_asked"] is True and rows["H"]["raw_top"] == 0.0
    # question in scope: a good part of it is found ; out of scope: nothing
    assert rows["A"]["coverage"] > 0.3 and rows["H"]["coverage"] == 0.0
    # threshold 0.0 refuses nothing more than the engine already does
    assert s["threshold_study"][0]["threshold"] == 0.0
    assert s["threshold_study"][0]["recall@10"] == pytest.approx(2 / 3)
    assert s["coverage_study"][0]["threshold"] == 0.0
    # latency instrumentation recorded on rows and summary
    assert all("latency_s" in r and r["latency_s"] >= 0.0 for r in report["rows"])
    lat = s["latency"]
    assert lat["cold_start_s"] >= 0.0
    assert lat["latency_mean_s"] >= 0.0
    assert lat["latency_p50_s"] >= 0.0
    assert lat["latency_p95_s"] >= lat["latency_p50_s"]


def test_latency_stats_percentiles_exclude_cold_start() -> None:
    rows = [{"latency_s": float(i)} for i in range(1, 21)]  # 1.0 .. 20.0
    stats = latency_stats(rows, cold_start_s=3.5)
    assert stats["cold_start_s"] == 3.5
    assert stats["latency_mean_s"] == pytest.approx(10.5)
    assert stats["latency_p50_s"] == pytest.approx(10.5)
    assert stats["latency_p95_s"] == pytest.approx(19.05)
    empty = latency_stats([], cold_start_s=1.2)
    assert empty == {"cold_start_s": 1.2, "latency_mean_s": None,
                     "latency_p50_s": None, "latency_p95_s": None}


# --- regression gate (§8.4) ----------------------------------------------------------------


def _summary_report(
    *,
    recall10: float = 0.9412,
    mrr: float = 0.720,
    abstention: float = 1.0,
    temporal_n: int = 0,
    temporal_acc: float | None = None,
    p95: float | None = 2.98,
    rerank_mode: str = "porte",
    with_rerank_study: bool = False,
) -> dict[str, Any]:
    ta: dict[str, Any] = (
        {"n": 0, "accuracy": None, "note": "en attente des questions datées DS4"}
        if temporal_n == 0
        else {"n": temporal_n, "passed": round(temporal_n * (temporal_acc or 0.0)),
              "accuracy": temporal_acc, "target": 0.90, "failed": []}
    )
    summary: dict[str, Any] = {
        "n_questions": 3,
        "core": {
            "n": 2,
            "recall@1": 0.5,
            "recall@3": 1.0,
            "recall@5": 1.0,
            "recall@10": recall10,
            "coverage@1": 0.5,
            "coverage@3": 1.0,
            "coverage@5": 1.0,
            "coverage@10": 1.0,
            "mrr": mrr,
        },
        "per_kind_recall@10": {"sujet": recall10},
        "abstention": abstention,
        "temporal_accuracy": ta,
        "false_refusals": [],
        "missed@10": [],
        "multi_source": {"n": 0, "ids": [], "coverage@1": None, "coverage@3": None,
                         "coverage@5": None, "coverage@10": None, "recall@10": None},
        "threshold_study": [{"threshold": 0.0, "recall@10": recall10,
                             "abstention": abstention, "core_refused": []}],
        "coverage_study": [{"threshold": 0.0, "recall@10": recall10,
                            "abstention": abstention, "core_refused": []}],
        "retrieval": "hybride local (BM25 + dense local, RRF)",
        "latency": {
            "cold_start_s": 1.0,
            "latency_mean_s": 1.2,
            "latency_p50_s": 1.1,
            "latency_p95_s": p95,
        },
        "dense_local": {"mode": "on", "model": "intfloat/multilingual-e5-small",
                        "revision": "614241f6" + "0" * 32, "corpus_sha256": "abc"},
        "rerank": {
            "mode": rerank_mode,
            "backend": "onnx" if rerank_mode != "off" else None,
            "model": "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1" if rerank_mode != "off" else None,
            "revision": "1427fd65" + "0" * 32 if rerank_mode != "off" else None,
            "n": 25 if rerank_mode != "off" else None,
            "max_windows": 3 if rerank_mode != "off" else None,
            "min": 0.2 if rerank_mode == "porte" else None,
            "seconds_per_question": 1.2,
            "cold_start_s": 1.0,
            "latency_mean_s": 1.2,
            "latency_p50_s": 1.1,
            "latency_p95_s": p95,
        },
    }
    if with_rerank_study:
        summary["rerank_study"] = [{"threshold": 0.2, "recall@10": recall10,
                                    "abstention": abstention, "in_scope_refused": []}]
    return {
        "golden_set_version": "test",
        "date": "2026-12-03",
        "skipped_a_completer": [],
        "targets": {"recall_at_10": 0.88, "abstention": 0.85},
        "summary": summary,
        "rows": [
            {"id": "Q1", "kind": "sujet", "mode": "live", "status": "ok", "rank": 1,
             "ranks": {"CCS-BTP-ART-1": 1}, "top1": "CCS-BTP-ART-1", "raw_top": 5.0,
             "coverage": 0.8, "cosine": None, "rerank_top": 0.9, "rank_ungated": 1,
             "latency_s": 1.1, "reference_date": None, "temporal_ok": None,
             "article_number_asked": False, "expected": ["CCS-BTP-ART-1"]},
            {"id": "H1", "kind": "hors_perimetre", "mode": "live", "status": "refus", "rank": None,
             "ranks": {}, "top1": None, "raw_top": 0.0, "coverage": 0.0, "cosine": None,
             "rerank_top": 0.01, "rank_ungated": None, "latency_s": 1.0, "reference_date": None,
             "temporal_ok": None, "article_number_asked": False, "expected": []},
        ],
    }


def test_find_default_baseline_priority_and_errors(tmp_path: Path) -> None:
    assert find_default_baseline(RESULTS).name == "2026-12-03-hybride-rerank-porte-n25-min0.2.json"

    with pytest.raises(SystemExit, match="introuvable"):
        find_default_baseline(tmp_path / "missing")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SystemExit, match="Aucun fichier baseline"):
        find_default_baseline(empty)

    # Priority: hybride-rerank-porte > hybride > rerank-porte > plain
    (empty / "2026-12-10.json").write_text("{}", encoding="utf-8")
    assert find_default_baseline(empty).name == "2026-12-10.json"

    (empty / "2026-12-02-rerank-porte-n30-min0.24.json").write_text("{}", encoding="utf-8")
    assert find_default_baseline(empty).name == "2026-12-02-rerank-porte-n30-min0.24.json"

    (empty / "2026-12-01-hybride.json").write_text("{}", encoding="utf-8")
    assert find_default_baseline(empty).name == "2026-12-01-hybride.json"

    (empty / "2026-12-03-hybride-rerank-porte-n25-min0.2.json").write_text("{}", encoding="utf-8")
    (empty / "2026-12-05-hybride-rerank-porte-n25-min0.2.json").write_text("{}", encoding="utf-8")
    assert find_default_baseline(empty).name == "2026-12-05-hybride-rerank-porte-n25-min0.2.json"
    assert (
        find_default_baseline(
            empty, exclude=empty / "2026-12-05-hybride-rerank-porte-n25-min0.2.json"
        ).name
        == "2026-12-03-hybride-rerank-porte-n25-min0.2.json"
    )


def test_compare_to_baseline_zero_one_and_two_regressions(tmp_path: Path) -> None:
    base_path = tmp_path / "baseline.json"
    base = _summary_report(recall10=0.94, mrr=0.72, abstention=1.0, p95=2.90)

    # 0 regression (small latency rise +10 % within 20 % and <= 4.0 s is OK)
    ok_run = _summary_report(recall10=0.94, mrr=0.73, abstention=1.0, p95=3.19)
    rep_ok = compare_to_baseline(ok_run, base, base_path)
    assert rep_ok.n_regressions == 0 and not rep_ok.failed
    table_ok = format_regression_table(rep_ok)
    assert "Verdict : OK (0 régression)" in table_ok
    assert "IGNORÉ (n=0)" in table_ok

    # 1 isolated regression (MRR drop only) -> warning, not failing
    one_reg = _summary_report(recall10=0.94, mrr=0.65, abstention=1.0, p95=2.90)
    rep_one = compare_to_baseline(one_reg, base, base_path)
    assert rep_one.n_regressions == 1 and not rep_one.failed
    assert [c.name for c in rep_one.regressions] == ["core.mrr"]
    assert "AVERTISSEMENT" in format_regression_table(rep_one)

    # >= 2 regressions (recall@10 + latency > +20 %) -> failing
    two_reg = _summary_report(recall10=0.88, mrr=0.72, abstention=1.0, p95=3.60)
    rep_two = compare_to_baseline(two_reg, base, base_path)
    assert rep_two.n_regressions == 2 and rep_two.failed
    assert {c.name for c in rep_two.regressions} == {"core.recall_at_10", "latency.latency_p95_s"}
    assert "ÉCHEC" in format_regression_table(rep_two)


def test_compare_to_baseline_temporal_and_latency_ceiling(tmp_path: Path) -> None:
    base_path = tmp_path / "baseline.json"
    # Temporal compared ONLY when n > 0 in both runs; latency > 4.0s fails even if < +20%
    base = _summary_report(temporal_n=10, temporal_acc=0.95, p95=3.80)
    curr = _summary_report(temporal_n=10, temporal_acc=0.85, p95=4.10)
    rep = compare_to_baseline(curr, base, base_path)
    assert rep.failed and rep.n_regressions == 2
    assert {c.name for c in rep.regressions} == {
        "temporal_accuracy.accuracy",
        "latency.latency_p95_s",
    }

    # Missing latency in current -> IGNORÉ, missing latency in baseline but current > 4.0s -> RÉGRESSION
    no_lat_curr = _summary_report(p95=None)
    rep_no_lat = compare_to_baseline(no_lat_curr, base, base_path)
    lat_check = next(c for c in rep_no_lat.checks if c.name == "latency.latency_p95_s")
    assert lat_check.status == "IGNORÉ" and not lat_check.regressed

    no_lat_base = _summary_report(p95=None)
    slow_curr = _summary_report(p95=4.50)
    rep_slow = compare_to_baseline(slow_curr, no_lat_base, base_path)
    lat_slow = next(c for c in rep_slow.checks if c.name == "latency.latency_p95_s")
    assert lat_slow.regressed and lat_slow.status == "RÉGRESSION"


@pytest.mark.parametrize(
    ("curr_kwargs", "expected_rc", "expected_text"),
    [
        ({"recall10": 0.94, "mrr": 0.72, "abstention": 1.0, "p95": 2.95}, 0, "Verdict : OK"),
        ({"recall10": 0.94, "mrr": 0.60, "abstention": 1.0, "p95": 2.95}, 0, "AVERTISSEMENT"),
        ({"recall10": 0.80, "mrr": 0.60, "abstention": 1.0, "p95": 2.95}, 1, "ÉCHEC"),
        ({"recall10": 0.80, "mrr": 0.72, "abstention": 0.75, "p95": 4.50}, 1, "ÉCHEC"),
    ],
)
def test_metrics_cli_regression_exit_codes(
    live_store: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    curr_kwargs: dict[str, Any],
    expected_rc: int,
    expected_text: str,
) -> None:
    baseline = tmp_path / "2026-12-03-hybride-rerank-porte-n25-min0.2.json"
    baseline.write_text(
        json.dumps(_summary_report(recall10=0.94, mrr=0.72, abstention=1.0, p95=2.95)),
        encoding="utf-8",
    )
    simulated = _summary_report(
        temporal_n=5, temporal_acc=1.0, with_rerank_study=True, **curr_kwargs
    )
    monkeypatch.setattr(metrics_mod, "load_store", lambda: live_store)
    monkeypatch.setattr(metrics_mod, "evaluate", lambda _g, _s: simulated)

    rc = metrics_mod.main(["--no-save", "--baseline", str(baseline)])
    out = capsys.readouterr().out
    assert rc == expected_rc
    assert "Métrique" in out and "Baseline" in out and "Courant" in out and "Delta" in out
    assert expected_text in out


def test_metrics_cli_saves_results_and_handles_flags_and_errors(
    live_store: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    base_file = results_dir / "2026-12-03-hybride-rerank-porte-n25-min0.2.json"
    base_report = _summary_report(recall10=0.94, mrr=0.72, abstention=1.0, p95=2.95)
    base_file.write_text(json.dumps(base_report), encoding="utf-8")

    monkeypatch.setattr(metrics_mod, "RESULTS", results_dir)
    monkeypatch.setattr(metrics_mod, "load_store", lambda: live_store)
    monkeypatch.setattr(metrics_mod, "evaluate", lambda _g, _s: base_report)
    for var in ("DS2_RERANK_N", "DS2_RERANK_MIN", "DS2_RERANK_MAX_WINDOWS"):
        monkeypatch.delenv(var, raising=False)

    rc = metrics_mod.main([
        "--rerank", "porte",
        "--rerank-n", "25",
        "--rerank-min", "0.2",
        "--rerank-max-windows", "3",
        "--dense-local", "on",
        "--check-regression",
    ])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Verdict : OK" in out
    assert "->" in out

    # Missing baseline -> SystemExit
    with pytest.raises(SystemExit, match="Baseline introuvable"):
        metrics_mod.main(["--no-save", "--baseline", str(tmp_path / "nope.json")])

    # Missing corpus -> SystemExit
    monkeypatch.setattr(metrics_mod, "load_store", lambda: None)
    with pytest.raises(SystemExit, match="Corpus absent"):
        metrics_mod.main(["--no-save"])


def test_find_candidates_cli_filters_and_missing_corpus(
    live_store: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    find_candidates.main(["عطلة"])
    out = capsys.readouterr().out
    assert "CCS-BTP-ART-1" in out and "1 article(s)" in out

    find_candidates.main(["عطلة", "--source", "CCS-BTP", "--sector", "btp"])
    assert "1 article(s)" in capsys.readouterr().out

    find_candidates.main(["عطلة", "--source", "AUTRE-SOURCE"])
    assert "0 article(s)" in capsys.readouterr().out

    find_candidates.main(["عطلة", "--sector", "banques"])
    assert "0 article(s)" in capsys.readouterr().out

    monkeypatch.setattr(find_candidates, "load_store", lambda: None)
    with pytest.raises(SystemExit, match="Corpus absent"):
        find_candidates.main(["عطلة"])
