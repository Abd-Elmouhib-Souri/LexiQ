"""Reranker tests (search/rerank.py, DS2_RERANK=off|ordre).

A FAKE scorer is injected (rerank._override): no torch, no model, no network. The search
runs on the COMMITTED corpus (3743 articles, frozen by hash in test_legal_corpus_committed),
BM25 only (dense cut), so the frozen OFF snapshot and the D27 refusals mean what they say.
Only ids, ranks and scores are compared: no article text is printed (NDA).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from src.legal_retrieval.contract.handler import (
    CONTRACT_VERSION,
    handle,
    validation_errors,
)
from src.legal_retrieval.corpus.store import CorpusStore, load_store
from src.legal_retrieval.evaluation import metrics
from src.legal_retrieval.search import bm25, rerank

HERE = Path(__file__).resolve().parent
SNAPSHOT = HERE / "fixtures" / "ranked_groups_off.json"
REPO_ROOT = HERE.parents[2]


class FakeScorer:
    """Deterministic "relevance" from a hash of the text: an order unrelated to BM25."""

    model = "fake-reranker"
    revision = "0" * 40

    def __init__(self) -> None:
        self.calls: list[list[str]] = []  # texts received, per call

    @staticmethod
    def logit(text: str) -> float:
        # in [-5, 5): a different order from the BM25 one, the same at every run
        return int(hashlib.sha256(text.encode()).hexdigest()[:6], 16) % 1000 / 100 - 5

    def score(self, question: str, texts: list[str]) -> list[float]:
        self.calls.append(list(texts))
        return [self.logit(t) for t in texts]


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test: committed corpus, BM25 only, rerank explicitly off, no fake, empty memo."""
    monkeypatch.delenv("DS2_CORPUS_DIR", raising=False)
    monkeypatch.setenv("DS2_RERANK", "off")
    monkeypatch.setenv("DS2_DENSE_LOCAL", "off")
    monkeypatch.delenv("DS2_RERANK_N", raising=False)
    monkeypatch.delenv("DS2_RERANK_MIN", raising=False)
    monkeypatch.delenv("DS2_RERANK_MAX_WINDOWS", raising=False)
    monkeypatch.delenv("DS2_RERANK_BACKEND", raising=False)
    monkeypatch.delenv("DS2_RERANK_MODEL", raising=False)
    monkeypatch.delenv("DS2_RERANK_ONNX_DIR", raising=False)
    # a locally built Gemini cache would turn the search hybrid: the snapshot is BM25 only
    monkeypatch.setattr(bm25, "dense_scores", lambda *args, **kwargs: None)
    monkeypatch.setattr(rerank, "_override", None)
    rerank._memo.clear()
    rerank._local_model.cache_clear()


@pytest.fixture
def store() -> CorpusStore:
    loaded = load_store()
    assert loaded is not None, "corpus committé absent"
    return loaded


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeScorer:
    """Flag on ("ordre") with the fake scorer."""
    scorer = FakeScorer()
    monkeypatch.setattr(rerank, "_override", scorer)
    monkeypatch.setenv("DS2_RERANK", "ordre")
    return scorer


def _golden() -> list[dict[str, Any]]:
    return metrics.load_golden()["questions"]


def _request(question: dict[str, Any], top_k: int = 10) -> dict[str, Any]:
    return {"contract_version": CONTRACT_VERSION, "request_id": f"t-{question['id']}",
            "query": question["question"], "sector": question.get("sector"), "top_k": top_k}


def _ranked(question: dict[str, Any], store: CorpusStore) -> list[tuple[str, float]]:
    return bm25.ranked_groups({"query": question["question"], "sector": question.get("sector")},
                              store)


def _block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any connection attempt fails the test: proves that nothing tried to go out."""
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("tentative de connexion réseau")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


# --- OFF: strictly the delivered search ------------------------------------------------

@pytest.mark.parametrize("flag", ["off", " OFF "])
def test_off_equals_the_snapshot_frozen_before_the_reranker(
        flag: str, store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DS2_RERANK", flag)
    frozen = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert frozen["articles"] == sum(len(v) for v in store.groups.values())  # same corpus
    golden = {q["id"]: q for q in _golden()}
    assert set(frozen["questions"]) == set(golden)  # the WHOLE golden set, not a sample
    for qid, expected in frozen["questions"].items():
        flat = [[g, s] for g, s in _ranked(golden[qid], store)]
        # full list: length + hash (same JSON form as when frozen); top in clear for the diff
        assert len(flat) == expected["n"], qid
        assert flat[: frozen["top"]] == expected["top"], qid
        digest = hashlib.sha256(json.dumps(flat, separators=(",", ":")).encode()).hexdigest()
        assert digest == expected["sha256"], qid


def test_off_never_imports_torch_nor_transformers() -> None:
    # fresh interpreter: another test of this session may already have imported torch
    code = (
        "import sys; sys.path.insert(0, '.')\n"
        "from src.legal_retrieval.contract.handler import handle\n"
        "r = handle({'contract_version': 'legal_retrieval.v0', 'query': 'منحة النقل'})\n"
        "assert r['mode'] == 'live' and r['status'] == 'ok', r['status']\n"
        "print(sorted(m for m in ('torch', 'transformers', 'onnxruntime') if m in sys.modules))\n")
    env = {k: v for k, v in os.environ.items()
           if k not in ("DS2_RERANK", "DS2_RERANK_N", "DS2_CORPUS_DIR",
                        "DS2_RERANK_BACKEND", "DS2_RERANK_MODEL", "DS2_RERANK_MAX_WINDOWS",
                        "DS2_DENSE_LOCAL")}
    env["DS2_RERANK"] = "off"
    env["DS2_DENSE_LOCAL"] = "off"
    out = subprocess.run([sys.executable, "-c", code], check=False, cwd=REPO_ROOT, env=env,
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip() == "[]"


def test_flag_is_read_at_call_time_and_a_wrong_value_is_an_error(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DS2_RERANK", raising=False)
    # production default without env vars: porte, N=25, min=0.20
    assert rerank.config() == rerank.Config("porte", rerank.DEFAULT_N, rerank.DEFAULT_MIN)
    assert rerank.enabled()
    monkeypatch.setenv("DS2_RERANK", "off")
    assert rerank.config() == rerank.Config("off", rerank.DEFAULT_N) and not rerank.enabled()
    monkeypatch.setenv("DS2_RERANK", "ordre")
    monkeypatch.setenv("DS2_RERANK_N", "7")
    assert rerank.config() == rerank.Config("ordre", 7) and rerank.enabled()
    monkeypatch.setenv("DS2_RERANK", "inconnu")  # unknown mode: refused, never a silent off
    with pytest.raises(rerank.RerankError, match="inconnu"):
        rerank.config()
    monkeypatch.setenv("DS2_RERANK", "ordre")
    monkeypatch.setenv("DS2_RERANK_N", "0")
    with pytest.raises(rerank.RerankError):
        rerank.config()


# --- ON ("ordre"): order of the fake, everything else as before ------------------------

def test_order_follows_the_scorer_on_top_n_and_keeps_the_rest(
        fake: FakeScorer, store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    n = 5
    question = next(q for q in _golden() if q["id"] == "G02")  # many BM25 candidates
    monkeypatch.setenv("DS2_RERANK", "off")
    before = [g for g, _ in _ranked(question, store)]
    monkeypatch.setenv("DS2_RERANK", "ordre")
    monkeypatch.setenv("DS2_RERANK_N", str(n))
    after = _ranked(question, store)
    groups = [g for g, _ in after]
    assert len(before) > n
    # the N first: re-sorted by the fake's probability (stable for ties)
    expected_head = sorted(before[:n],
                           key=lambda g: -rerank.sigmoid(fake.logit(rerank.text_of(store, g))))
    assert groups[:n] == expected_head
    assert groups[n:] == before[n:]  # beyond N: the previous order, untouched
    assert fake.calls == [[rerank.text_of(store, g) for g in before[:n]]]  # N texts, once
    scores = [s for _, s in after]
    assert scores[0] == 1.0 and all(0.0 <= s <= 1.0 for s in scores)
    assert scores == sorted(scores, reverse=True)  # the tail stays under the head


def test_article_numbers_stay_first_and_are_never_rescored(
        fake: FakeScorer, store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    question = next(q for q in _golden()
                    if q["kind"] == "numero" and bm25._exact_groups(store, q["question"],
                                                                     q.get("sector")))
    exact = bm25._exact_groups(store, question["question"], question.get("sector"))
    after = _ranked(question, store)
    assert after[: len(exact)] == [(g, 1.0) for g in exact]  # first, score 1.0, same order
    sent = {t for call in fake.calls for t in call}
    assert not sent & {rerank.text_of(store, g) for g in exact}  # never given to the model


def test_contract_kept_with_rerank(fake: FakeScorer, store: CorpusStore) -> None:
    question = next(q for q in _golden() if q["id"] == "G02")
    response = handle(_request(question, top_k=10))
    assert response["status"] == "ok" and response["mode"] == "live"
    assert validation_errors(response, "search_response") == []
    groups = list(dict.fromkeys(r["version_group"] for r in response["results"]))
    assert 0 < len(groups) <= 10  # top_k counts articles
    for g in groups:  # D17: every kept article comes with ALL its versions
        assert sorted(r["article_id"] for r in response["results"] if r["version_group"] == g) \
            == sorted(a["article_id"] for a in store.find_group(g))
    assert all(0.0 <= r["score"] <= 1.0 for r in response["results"])
    assert fake.calls  # the reranker really ran


def test_ordre_refuses_exactly_the_questions_off_refuses(
        store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    def refused() -> set[str]:
        return {q["id"] for q in _golden() if handle(_request(q))["status"] == "refus"}

    off = refused()
    monkeypatch.setattr(rerank, "_override", FakeScorer())
    monkeypatch.setenv("DS2_RERANK", "ordre")
    assert refused() == off  # D27 gate unchanged: re-sorting never adds nor removes a refusal
    assert off  # the golden set does contain refusals (else this test proves nothing)


def test_top_signals_gives_rerank_top_only_with_the_flag(
        store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    question = next(q for q in _golden() if q["id"] == "G02")
    request = {"query": question["question"], "sector": question.get("sector")}
    assert bm25.top_signals(request, store)["rerank_top"] is None  # off: nothing computed
    fake = FakeScorer()
    monkeypatch.setattr(rerank, "_override", fake)
    monkeypatch.setenv("DS2_RERANK", "ordre")
    best = bm25.ranked_groups(request, store)[0][0]  # search first: fills the memo
    calls = len(fake.calls)
    top = bm25.top_signals(request, store)["rerank_top"]
    assert top == pytest.approx(rerank.sigmoid(fake.logit(rerank.text_of(store, best))))
    assert len(fake.calls) == calls  # same pairs: served from the memo, model not re-run


def test_measure_records_what_really_ran(store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rerank, "_override", FakeScorer())
    monkeypatch.setenv("DS2_RERANK", "ordre")
    monkeypatch.setenv("DS2_RERANK_N", "20")
    report = metrics.evaluate(metrics.load_golden(), store)
    info = report["summary"]["rerank"]
    assert info["mode"] == "ordre" and info["n"] == 20
    assert info["model"] == "fake-reranker" and info["revision"] == "0" * 40
    assert info["seconds_per_question"] >= 0
    assert all("rerank_top" in r for r in report["rows"])
    assert metrics.results_name("2026-11-29", report["summary"]) == "2026-11-29-rerank-ordre-n20.json"
    assert metrics.results_name("2026-11-29", {"rerank": {"mode": "off"}}) == "2026-11-29.json"


# --- "porte": the D27 gate replaced by a gate on the best rerank probability -----------

class ConstScorer:
    """Same logit for every text: the best rerank probability is sigmoid(logit), exactly."""

    revision = "1" * 40

    def __init__(self, logit: float) -> None:
        self.logit = logit
        self.model = f"const-{logit}"  # its own memo key: never mixed with another fake
        self.calls: list[list[str]] = []

    def score(self, question: str, texts: list[str]) -> list[float]:
        self.calls.append(list(texts))
        return [self.logit] * len(texts)


def _porte(monkeypatch: pytest.MonkeyPatch, logit: float, minimum: float) -> ConstScorer:
    """Flag "porte", threshold `minimum`, every candidate at sigmoid(logit)."""
    scorer = ConstScorer(logit)
    monkeypatch.setattr(rerank, "_override", scorer)
    monkeypatch.setenv("DS2_RERANK", "porte")
    monkeypatch.setenv("DS2_RERANK_MIN", str(minimum))
    return scorer


def _q(qid: str) -> dict[str, Any]:
    return next(q for q in _golden() if q["id"] == qid)


def test_porte_threshold_is_read_at_call_time_and_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DS2_RERANK", "porte")
    assert rerank.config().min_score == rerank.DEFAULT_MIN == 0.20  # default
    monkeypatch.setenv("DS2_RERANK_MIN", "0.2")
    assert rerank.config().min_score == 0.2  # read at the call, not at import
    for bad in ("0", "1", "-0.1", "1.5", "abc"):  # outside ]0, 1[ or not a number
        monkeypatch.setenv("DS2_RERANK_MIN", bad)
        with pytest.raises(rerank.RerankError, match="DS2_RERANK_MIN"):
            rerank.config()
    # off / ordre never read it: a wrong value cannot change the delivered search
    for mode in ("off", "ordre"):
        monkeypatch.setenv("DS2_RERANK", mode)
        assert rerank.config().mode == mode


def test_porte_refuses_below_the_threshold_and_answers_at_or_above(
        store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    question = _q("G02")  # answered by off: it has many candidates
    p = rerank.sigmoid(0.0)  # = 0.5, the best (and only) probability of every candidate
    _porte(monkeypatch, 0.0, 0.6)
    assert _ranked(question, store) == []  # 0.5 < 0.6: refusal
    assert handle(_request(question))["status"] == "refus"
    _porte(monkeypatch, 0.0, p)  # threshold == best probability: answers (>=, not >)
    assert _ranked(question, store)
    response = handle(_request(question))
    assert response["status"] == "ok" and validation_errors(response, "search_response") == []


def test_porte_without_any_candidate_refuses_without_calling_the_model(
        store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    question = _q("F01")  # no word in common with the corpus (raw = 0): no BM25 candidate
    scorer = _porte(monkeypatch, 10.0, 0.01)  # the scorer would say "relevant" to anything
    assert _ranked(question, store) == []
    assert scorer.calls == []  # nothing to re-score, nothing sent to the model


def test_porte_always_answers_an_article_number(
        store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    question = next(q for q in _golden()
                    if q["kind"] == "numero" and bm25._exact_groups(store, q["question"],
                                                                     q.get("sector")))
    exact = bm25._exact_groups(store, question["question"], question.get("sector"))
    scorer = _porte(monkeypatch, -50.0, 0.99)  # every candidate hopeless, threshold very high
    after = _ranked(question, store)
    assert after[: len(exact)] == [(g, 1.0) for g in exact]  # answered, exact articles first
    sent = {t for call in scorer.calls for t in call}
    assert not sent & {rerank.text_of(store, g) for g in exact}  # never re-scored


def test_porte_answers_a_question_d27_refuses_when_the_rerank_is_high(
        store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    question = _q("G06")  # refused by D27 (raw 7.2 < 8.0 and coverage 0.16 < 0.5)
    assert handle(_request(question))["status"] == "refus"  # off: refused
    _porte(monkeypatch, 3.0, 0.5)  # sigmoid(3) = 0.95 >= 0.5
    response = handle(_request(question))
    assert response["status"] == "ok"  # porte: D27 not applied, the rerank gate lets it pass
    assert bm25.MIN_RAW == 8.0 and bm25.MIN_COVERAGE == 0.5  # D27 itself untouched


def test_off_and_ordre_unchanged_once_porte_exists(
        store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    # a porte threshold in the environment must have no effect on off / ordre
    monkeypatch.setenv("DS2_RERANK_MIN", "0.99")
    frozen = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    golden = {q["id"]: q for q in _golden()}
    for qid, expected in frozen["questions"].items():  # off == frozen snapshot
        flat = [[g, s] for g, s in _ranked(golden[qid], store)]
        digest = hashlib.sha256(json.dumps(flat, separators=(",", ":")).encode()).hexdigest()
        assert digest == expected["sha256"], qid
    off = {q["id"] for q in _golden() if handle(_request(q))["status"] == "refus"}
    monkeypatch.setattr(rerank, "_override", FakeScorer())
    monkeypatch.setenv("DS2_RERANK", "ordre")
    assert {q["id"] for q in _golden() if handle(_request(q))["status"] == "refus"} == off


def test_measure_in_porte_records_the_threshold_and_the_rerank_study(
        store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rerank, "_override", FakeScorer())
    monkeypatch.setenv("DS2_RERANK", "porte")  # default threshold 0.24
    report = metrics.evaluate(metrics.load_golden(), store)
    s = report["summary"]
    assert s["rerank"]["mode"] == "porte" and s["rerank"]["min"] == rerank.DEFAULT_MIN
    study = {t["threshold"]: t for t in s["rerank_study"]}
    assert {0.01, 0.03, 0.05, 0.1, rerank.DEFAULT_MIN} <= set(study)  # the requested series is there
    for t in study.values():
        assert 0.0 <= t["abstention"] <= 1.0 and 0.0 <= t["recall@10"] <= 1.0
    # replaying the run's own threshold gives the run's own refusals (same rule, same data)
    run_refused = {r["id"] for r in report["rows"] if r["status"] == "refus"}
    assert set(study[rerank.DEFAULT_MIN]["in_scope_refused"]) == run_refused - {
        r["id"] for r in report["rows"] if r["kind"] == "hors_perimetre"}
    expected_name = f"2026-11-29-rerank-porte-n{rerank.DEFAULT_N}-min{rerank.DEFAULT_MIN:g}.json"
    assert metrics.results_name("2026-11-29", s) == expected_name
    # ordre: no rerank_study, no threshold
    monkeypatch.setenv("DS2_RERANK", "ordre")
    s2 = metrics.evaluate(metrics.load_golden(), store)["summary"]
    assert "rerank_study" not in s2 and s2["rerank"]["min"] is None


# --- flag on but unable to run: explicit error, no network, no fallback ---------------

def test_flag_on_without_torch_is_an_explicit_error_without_network(
        store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    _block_network(monkeypatch)
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")  # restored after the test (the loader sets "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setitem(sys.modules, "torch", None)  # "import torch" -> ImportError
    monkeypatch.setenv("DS2_RERANK", "ordre")
    monkeypatch.setenv("DS2_RERANK_BACKEND", "torch")
    with pytest.raises(rerank.RerankError, match="requirements-rerank"):
        rerank.scorer()
    question = next(q for q in _golden() if q["id"] == "G02")
    # through the contract: "erreur", never a BM25 answer passed off as reranked
    assert handle(_request(question))["status"] == "erreur"
    with pytest.raises(rerank.RerankError):  # the measure refuses to run at all
        metrics.evaluate(metrics.load_golden(), store)


def test_flag_on_without_onnxruntime_is_an_explicit_error_without_network(
        store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    _block_network(monkeypatch)
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setitem(sys.modules, "onnxruntime", None)  # "import onnxruntime" -> ImportError
    monkeypatch.setenv("DS2_RERANK", "ordre")
    monkeypatch.setenv("DS2_RERANK_BACKEND", "onnx")
    with pytest.raises(rerank.RerankError, match="requirements-rerank"):
        rerank.scorer()
    question = next(q for q in _golden() if q["id"] == "G02")
    assert handle(_request(question))["status"] == "erreur"
    with pytest.raises(rerank.RerankError):
        metrics.evaluate(metrics.load_golden(), store)


def test_missing_model_is_an_explicit_error_without_download(
        monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("transformers")  # without it, the test above already covers the case
    _block_network(monkeypatch)
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    with pytest.raises(rerank.RerankError, match="absent du cache local"):
        rerank.CrossEncoder(model="ds2-test/modele-absent", revision="0" * 40)
    assert os.environ["HF_HUB_OFFLINE"] == "1"  # the loader forced offline mode


# --- the real local model (skipped when torch or the cache is missing) -----------------

def test_real_model_offline_ranks_and_reads_long_articles(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")  # restored after the test (the loader sets "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    _block_network(monkeypatch)  # loading AND scoring with every connection refused
    try:  # checked here, not at collection: loading 2 GB must not slow every test run
        model = rerank.CrossEncoder()
    except rerank.RerankError as error:
        pytest.skip(f"torch ou modèle local absent : {error}")
    question = "ما هي مدة العطلة السنوية خالصة الأجر؟"  # synthetic texts, not the corpus
    answer = "يتمتع العامل بعطلة سنوية خالصة الأجر مدتها يوم ونصف عن كل شهر عمل فعلي."
    filler = "تصرف منحة النقل شهريا لكل عامل حسب الاتفاقية. " * 150  # > 1500 tokens
    short, off_topic, filler_only, long_end = model.score(
        question, [answer, "الطقس جميل اليوم.", filler, filler + answer])
    assert short > off_topic  # the relevant text first
    assert all(math.isfinite(x) for x in (short, off_topic, filler_only, long_end))
    # answer only in the LAST window: a plain 512-token cut would give filler_only here.
    # (the score stays below `short`: in its window the answer shares room with the filler)
    assert long_end > filler_only + 1.0
    assert model.last_max_windows_per_doc <= rerank.MAX_WINDOWS_PER_DOC


def test_real_onnx_model_offline_ranks_and_reads_long_articles(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    _block_network(monkeypatch)
    try:
        model = rerank.OnnxCrossEncoder()
    except rerank.RerankError as error:
        pytest.skip(f"onnxruntime ou modèle ONNX local absent : {error}")
    question = "ما هي مدة العطلة السنوية خالصة الأجر؟"
    answer = "يتمتع العامل بعطلة سنوية خالصة الأجر مدتها يوم ونصف عن كل شهر عمل فعلي."
    filler = "تصرف منحة النقل شهريا لكل عامل حسب الاتفاقية. " * 150
    short, off_topic, filler_only, long_end = model.score(
        question, [answer, "الطقس جميل اليوم.", filler, filler + answer])
    assert short > off_topic
    assert all(math.isfinite(x) for x in (short, off_topic, filler_only, long_end))
    assert long_end > filler_only + 1.0
    assert model.last_max_windows_per_doc <= rerank.MAX_WINDOWS_PER_DOC


# --- bounded sliding windows (lexical pre-selection) -----------------------------------

def test_max_windows_config_read_at_call_time_and_checked(
        monkeypatch: pytest.MonkeyPatch) -> None:
    assert rerank.config().max_windows == rerank.MAX_WINDOWS_PER_DOC == 3
    monkeypatch.setenv("DS2_RERANK_MAX_WINDOWS", "5")
    assert rerank.config().max_windows == 5
    for bad in ("0", "-2", "abc"):
        monkeypatch.setenv("DS2_RERANK_MAX_WINDOWS", bad)
        with pytest.raises(rerank.RerankError, match="DS2_RERANK_MAX_WINDOWS"):
            rerank.config()


def test_select_windows_caps_long_doc_and_keeps_relevant_tail() -> None:
    question = "ما هي مدة العطلة السنوية خالصة الأجر؟"
    filler_win = "تصرف منحة النقل شهريا لكل عامل حسب الاتفاقية."
    relevant_win = "يتمتع العامل بعطلة سنوية خالصة الأجر مدتها يوم ونصف عن كل شهر عمل."
    # 60 windows (~24 000 tokens): relevant passage placed at the very end
    windows = [filler_win] * 59 + [relevant_win]
    chosen = rerank.select_windows(question, windows, max_windows=rerank.MAX_WINDOWS_PER_DOC)
    assert len(chosen) == rerank.MAX_WINDOWS_PER_DOC
    assert 59 in chosen  # relevant last window must be kept
    # short doc: all windows kept unchanged
    assert rerank.select_windows(question, [filler_win, relevant_win], max_windows=3) == [0, 1]
    # zero lexical overlap: deterministic tie-break keeps leading windows
    assert rerank.select_windows("كلمةغيرموجودة", [filler_win] * 10, max_windows=3) == [0, 1, 2]


def test_long_document_20k_tokens_never_exceeds_max_windows() -> None:
    """Even on a 20 000+ token document, the scorer forward pass receives <= MAX_WINDOWS_PER_DOC."""
    question = "ما هي مدة العطلة السنوية خالصة الأجر؟"
    filler_word = "نقل"
    # > 20 000 tokens in a single article, with the answer at the very end
    long_doc = (f"{filler_word} " * 20_500) + "العطلة السنوية خالصة الأجر يوم ونصف"

    class _FakeEncoded(dict[str, Any]):
        def __init__(self, data: dict[str, Any], seq_ids: list[list[int | None]]) -> None:
            super().__init__(data)
            self._seq_ids = seq_ids

        def sequence_ids(self, batch_index: int) -> list[int | None]:
            return self._seq_ids[batch_index]

    class _FakeTokenizer:
        def __init__(self) -> None:
            self._vocab: dict[str, int] = {}
            self._inv: dict[int, str] = {}

        def _encode_words(self, text: str) -> list[int]:
            ids: list[int] = []
            for word in text.split():
                if word not in self._vocab:
                    idx = len(self._vocab) + 1
                    self._vocab[word] = idx
                    self._inv[idx] = word
                ids.append(self._vocab[word])
            return ids

        def __call__(self, questions: list[str], texts: list[str], **kwargs: Any) -> _FakeEncoded:
            max_len = kwargs["max_length"]
            stride = kwargs["stride"]
            input_ids: list[list[int]] = []
            attention_mask: list[list[int]] = []
            mapping: list[int] = []
            seq_ids: list[list[int | None]] = []
            for doc_idx, (q, t) in enumerate(zip(questions, texts, strict=True)):
                q_ids = self._encode_words(q)
                t_ids = self._encode_words(t)
                chunk_cap = max_len - len(q_ids) - 3
                step = max(1, chunk_cap - stride)
                pos = 0
                while pos < len(t_ids) or pos == 0:
                    piece = t_ids[pos:pos + chunk_cap]
                    ids = [0] + q_ids + [0] + piece + [0]
                    sids: list[int | None] = (
                        [None] + [0] * len(q_ids) + [None] + [1] * len(piece) + [None]
                    )
                    input_ids.append(ids)
                    attention_mask.append([1] * len(ids))
                    mapping.append(doc_idx)
                    seq_ids.append(sids)
                    if pos + chunk_cap >= len(t_ids):
                        break
                    pos += step
            return _FakeEncoded(
                {"input_ids": input_ids, "attention_mask": attention_mask,
                 "overflow_to_sample_mapping": mapping},
                seq_ids,
            )

        def batch_decode(self, sequences: list[list[int]], **kwargs: Any) -> list[str]:
            return [" ".join(self._inv.get(i, "") for i in seq) for seq in sequences]

        def pad(self, encoded_inputs: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
            return encoded_inputs

    class _FakeLogits:
        def __init__(self, vals: list[float]) -> None:
            self._vals = vals

        def view(self, *args: Any) -> _FakeLogits:
            return self

        def float(self) -> _FakeLogits:
            return self

        def tolist(self) -> list[Any]:
            return self._vals

    class _FakeOutput:
        def __init__(self, vals: list[float]) -> None:
            self.logits = _FakeLogits(vals)

    class _FakeTorch:
        class _Ctx:
            def __enter__(self) -> None:
                return None

            def __exit__(self, *args: object) -> None:
                return None

        def inference_mode(self) -> _Ctx:
            return self._Ctx()

    tok = _FakeTokenizer()
    scored_batches: list[int] = []

    def fake_model(**batch: Any) -> _FakeOutput:
        ids_batch: list[list[int]] = batch["input_ids"]
        scored_batches.append(len(ids_batch))
        # give higher logit to windows containing the answer token
        target_id = tok._vocab.get("العطلة", -1)
        return _FakeOutput([5.0 if target_id in row else -2.0 for row in ids_batch])

    encoder = object.__new__(rerank.CrossEncoder)
    encoder.model = "fake-long"
    encoder.revision = "2" * 40
    encoder._max_windows = rerank.MAX_WINDOWS_PER_DOC
    encoder._tokenizer = tok  # type: ignore[assignment]
    encoder._model = fake_model
    encoder._torch = _FakeTorch()  # type: ignore[assignment]
    encoder.last_windows_count = 0
    encoder.last_max_windows_per_doc = 0

    # Verify the raw tokenization really produces > 50 windows for this 20k+ token doc
    raw_enc = tok([question], [long_doc], max_length=rerank.MAX_TOKENS, stride=rerank.STRIDE)
    assert len(raw_enc["input_ids"]) > 50

    scores = encoder.score(question, [long_doc])
    assert sum(scored_batches) == rerank.MAX_WINDOWS_PER_DOC
    assert encoder.last_windows_count == rerank.MAX_WINDOWS_PER_DOC
    assert encoder.last_max_windows_per_doc == rerank.MAX_WINDOWS_PER_DOC
    assert scores == [5.0]  # the answer window at the very end was selected and scored


# --- ONNX offline backend & strict revision pinning ------------------------------------

def test_backend_and_model_config_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DS2_RERANK_BACKEND", "invalide")
    with pytest.raises(rerank.RerankError, match="DS2_RERANK_BACKEND"):
        rerank.config()
    monkeypatch.setenv("DS2_RERANK_BACKEND", "onnx")
    monkeypatch.setenv("DS2_RERANK_MODEL", "unknown/unpinned-model")
    with pytest.raises(rerank.RerankError, match="DS2_RERANK_MODEL"):
        rerank.config()
    monkeypatch.setenv("DS2_RERANK_MODEL", "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1")
    cfg = rerank.config()
    assert cfg.backend == "onnx"
    assert cfg.model == "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    assert len(cfg.revision) == 40


def test_missing_onnx_model_is_an_explicit_error_without_fallback(
        tmp_path: Path, store: CorpusStore, monkeypatch: pytest.MonkeyPatch) -> None:
    _block_network(monkeypatch)
    monkeypatch.setenv("DS2_RERANK", "ordre")
    monkeypatch.setenv("DS2_RERANK_BACKEND", "onnx")
    monkeypatch.setenv("DS2_RERANK_ONNX_DIR", str(tmp_path))
    with pytest.raises(rerank.RerankError, match="modèle ONNX local absent"):
        rerank.scorer()
    question = _q("G02")
    assert handle(_request(question))["status"] == "erreur"
