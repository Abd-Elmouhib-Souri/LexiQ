"""Tests for local offline multilingual dense Stage-1 retrieval (search/dense_local.py)."""

from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from src.legal_retrieval.contract.handler import CONTRACT_VERSION, handle
from src.legal_retrieval.corpus.ingest_sections import run
from src.legal_retrieval.corpus.models import ArticleStatus, DocumentKind, LegalArticle
from src.legal_retrieval.corpus.normalize import normalize_arabic
from src.legal_retrieval.corpus.store import CorpusStore, load_store
from src.legal_retrieval.evaluation import metrics
from src.legal_retrieval.search import bm25, dense_local, rerank

# Semantic dimensions shared across Arabic, Tunisian dialect, and French
_CONCEPTS: tuple[tuple[str, ...], ...] = (
    ("عطل", "كونجي", "congé", "conge", "annuel"),
    ("وفا", "توفي", "décès", "deces"),
    ("نقل", "transport"),
    ("تجرب", "essai"),
)


class FakeLocalEncoder:
    """Deterministic multilingual bi-encoder fake verifying E5 prefixes without torch."""

    model = "fake/multilingual-e5-small"
    revision = "a" * 40
    query_prefix = "query: "
    passage_prefix = "passage: "

    def __init__(self) -> None:
        self.passage_inputs: list[str] = []
        self.query_inputs: list[str] = []

    def _vectorize(self, text: str) -> list[float]:
        norm = normalize_arabic(text).lower()
        return [0.05 + sum(norm.count(tok) for tok in group) for group in _CONCEPTS]

    def encode_passages(self, texts: list[str], batch_size: int = 32) -> Any:
        del batch_size
        prefixed = [f"{self.passage_prefix}{t}" for t in texts]
        self.passage_inputs.extend(prefixed)
        arr = np.asarray([self._vectorize(t) for t in prefixed], dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        return arr / np.where(norms > 0.0, norms, 1.0)

    def encode_query(self, question: str) -> Any:
        prefixed = f"{self.query_prefix}{question}"
        self.query_inputs.append(prefixed)
        vec = np.asarray(self._vectorize(prefixed), dtype=np.float32)
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm > 0.0 else vec


class HighScorer:
    """Reranker fake returning a fixed high logit so the porte gate lets semantic hits through."""

    model = "fake-high-reranker"
    revision = "b" * 40

    def score(self, question: str, texts: list[str]) -> list[float]:
        del question
        return [2.0] * len(texts)


def _block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("tentative de connexion réseau interdite")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def _section(article: str, text: str, heading: str | None = None) -> dict[str, Any]:
    heading = heading or f"الفصل {article}"
    return {
        "source_article": article,
        "source_heading": heading,
        "title": heading,
        "content_type": None,
        "content": text,
        "paragraphs": [text],
    }


def _build_synthetic_corpus(base: Path, *, death_text: str | None = None) -> Path:
    raw = base / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    files = {
        "الاتفاقية المشتركة القطاعية للبناء والأشغال العامة.json": [
            _section("1", death_text or "تسند منحة لعائلة العامل عند الوفاة."),
            _section("2", "تصرف منحة النقل شهريا ومنحة إضافية ومنحة لكل عامل."),
            _section("42", "تحدد شروط العمل الخاصة بالحضيرة.", "الفصل 42"),
        ],
        "الاتفاقية المشتركة القطاعية لقطاع البنوك.json": [
            _section("21", "يتمتع عون البنك بعطلة سنوية خالصة الأجر مدتها ثلاثون يوما."),
        ],
        "الاتفاقية المشتركة الاطارية.json": [
            _section("10", "مدة فترة التجربة ستة أشهر قبل الترسيم."),
        ],
    }
    for name, sections in files.items():
        (raw / name).write_text(json.dumps({"sections": sections}, ensure_ascii=False), encoding="utf-8")
    out = base / "corpus"
    run(raw, out)
    return out


@pytest.fixture(autouse=True)
def _clean_dense(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DS2_DENSE_DIR", str(tmp_path / "dense_cache"))
    monkeypatch.delenv("DS2_DENSE_MODEL", raising=False)
    monkeypatch.setattr(dense_local, "_override", None)
    monkeypatch.setattr(rerank, "_override", None)
    dense_local.clear_caches()
    rerank._memo.clear()


@pytest.fixture
def synthetic_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CorpusStore:
    corpus_path = _build_synthetic_corpus(tmp_path)
    monkeypatch.setenv("DS2_CORPUS_DIR", str(corpus_path))
    store = load_store()
    assert store is not None
    return store


def test_defaults_without_env_are_hybrid_and_pinned(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DS2_DENSE_LOCAL", raising=False)
    monkeypatch.delenv("DS2_DENSE_MODEL", raising=False)
    cfg = dense_local.config()
    assert cfg.mode == "on" and dense_local.enabled()
    assert cfg.model == "intfloat/multilingual-e5-small"
    assert len(cfg.revision) == 40
    assert cfg.query_prefix == "query: "
    assert cfg.passage_prefix == "passage: "


def test_invalid_dense_config_raises_explicit_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DS2_DENSE_LOCAL", "maybe")
    with pytest.raises(dense_local.DenseIndexError, match="DS2_DENSE_LOCAL"):
        dense_local.config()
    monkeypatch.setenv("DS2_DENSE_LOCAL", "on")
    monkeypatch.setenv("DS2_DENSE_MODEL", "unknown/unpinned")
    with pytest.raises(dense_local.DenseIndexError, match="DS2_DENSE_MODEL"):
        dense_local.config()


def test_build_index_writes_npy_and_sha256_meta_with_prefixes(
    synthetic_store: CorpusStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeLocalEncoder()
    monkeypatch.setattr(dense_local, "_override", fake)
    monkeypatch.setenv("DS2_DENSE_LOCAL", "on")

    target = dense_local.build_index(synthetic_store, fake)
    vec_path = target / dense_local.VECTORS_FILENAME
    meta_path = target / dense_local.META_FILENAME
    assert vec_path.is_file() and meta_path.is_file()

    expected_n = sum(len(v) for v in synthetic_store.groups.values())
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["corpus_sha256"] == dense_local.corpus_sha256(synthetic_store)
    assert meta["n_articles"] == expected_n
    assert meta["query_prefix"] == "query: "
    assert meta["passage_prefix"] == "passage: "
    assert all(p.startswith("passage: ") for p in fake.passage_inputs)

    vecs = np.load(vec_path, allow_pickle=False)
    assert vecs.shape == (expected_n, len(_CONCEPTS))
    assert vecs.dtype == np.float32
    np.testing.assert_allclose(np.linalg.norm(vecs, axis=1), 1.0, atol=1e-5)

    scores = dense_local.dense_scores("congé annuel", synthetic_store, set(synthetic_store.groups))
    assert fake.query_inputs == ["query: congé annuel"]
    assert max(scores, key=lambda g: scores[g]) == "CCS-BANQUES-ART-21"


def test_missing_index_raises_explicit_error_without_network_or_fallback(
    synthetic_store: CorpusStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    _block_network(monkeypatch)
    monkeypatch.setattr(dense_local, "_override", FakeLocalEncoder())
    monkeypatch.setenv("DS2_DENSE_LOCAL", "on")

    with pytest.raises(dense_local.DenseIndexError, match="index dense local absent"):
        dense_local.load_index(synthetic_store)

    response = handle({"contract_version": CONTRACT_VERSION, "query": "منحة النقل", "sector": "btp"})
    assert response["status"] == "erreur"

    golden = {
        "golden_set_version": "test",
        "questions": [
            {
                "id": "T1",
                "kind": "sujet",
                "question": "منحة النقل",
                "sector": "btp",
                "expected": ["CCS-BTP-ART-2"],
                "status": "complet",
            }
        ],
    }
    with pytest.raises(dense_local.DenseIndexError):
        metrics.evaluate(golden, synthetic_store)


def test_stale_sha256_raises_explicit_error_without_fallback(
    synthetic_store: CorpusStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _block_network(monkeypatch)
    fake = FakeLocalEncoder()
    monkeypatch.setattr(dense_local, "_override", fake)
    monkeypatch.setenv("DS2_DENSE_LOCAL", "on")

    dense_local.build_index(synthetic_store, fake)

    updated = _build_synthetic_corpus(tmp_path / "v2", death_text="نص قانوني مختلف تماما.")
    monkeypatch.setenv("DS2_CORPUS_DIR", str(updated))
    new_store = load_store()
    assert new_store is not None

    with pytest.raises(dense_local.DenseIndexError, match="SHA-256"):
        dense_local.load_index(new_store)

    response = handle({"contract_version": CONTRACT_VERSION, "query": "منحة النقل", "sector": "btp"})
    assert response["status"] == "erreur"


def test_missing_offline_model_raises_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("transformers")
    _block_network(monkeypatch)
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setitem(
        dense_local.KNOWN_MODELS,
        "ds2-test/dense-absent",
        dense_local.ModelSpec("0" * 40, "query: ", "passage: ", 512),
    )
    with pytest.raises(dense_local.DenseIndexError, match="absent du cache local"):
        dense_local.OfflineEncoder(model="ds2-test/dense-absent", revision="0" * 40)
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert os.environ["TRANSFORMERS_OFFLINE"] == "1"


def test_hybrid_stage1_handles_french_dialect_sector_filter_and_exact_article_priority(
    synthetic_store: CorpusStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeLocalEncoder()
    monkeypatch.setattr(dense_local, "_override", fake)
    monkeypatch.setattr(rerank, "_override", HighScorer())
    monkeypatch.setenv("DS2_DENSE_LOCAL", "on")
    monkeypatch.setenv("DS2_RERANK", "porte")
    monkeypatch.setenv("DS2_RERANK_MIN", "0.20")

    dense_local.build_index(synthetic_store, fake)

    # 1. French query (0 BM25 terms) finds the right banking leave article
    fr = handle(
        {
            "contract_version": CONTRACT_VERSION,
            "query": "Combien de jours de congé annuel ?",
            "sector": "banques",
        }
    )
    assert fr["status"] == "ok"
    assert fr["results"][0]["version_group"] == "CCS-BANQUES-ART-21"
    assert all(r["sector"] in (None, "banques") for r in fr["results"])

    # 2. Tunisian dialect query finds the right article via dense candidates
    dial = handle(
        {
            "contract_version": CONTRACT_VERSION,
            "query": "قداش من يوم كونجي؟",
            "sector": "banques",
        }
    )
    assert dial["status"] == "ok"
    assert dial["results"][0]["version_group"] == "CCS-BANQUES-ART-21"

    # 3. Sector filter excludes other sectors' dense hits (BTP must not return BANQUES)
    btp_only = handle(
        {
            "contract_version": CONTRACT_VERSION,
            "query": "congé annuel",
            "sector": "btp",
        }
    )
    assert all(r["sector"] in (None, "btp") for r in btp_only["results"])
    assert not any(r["version_group"] == "CCS-BANQUES-ART-21" for r in btp_only["results"])

    # 4. Exact article number always stays first with score 1.0
    exact = handle(
        {
            "contract_version": CONTRACT_VERSION,
            "query": "ماذا ينص الفصل 42 في congé annuel؟",
            "sector": "btp",
        }
    )
    assert exact["status"] == "ok"
    assert exact["results"][0]["version_group"] == "CCS-BTP-ART-42"
    assert exact["results"][0]["score"] == 1.0


def test_non_citable_pointer_excluded_from_dense_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    docs = [
        LegalArticle(
            article_id="CCS-BTP-ART-2-v1",
            source_id="CCS-BTP",
            article_number=2,
            article_label="الفصل 2",
            text="تصرف منحة النقل شهريا.",
            text_normalized=normalize_arabic("تصرف منحة النقل شهريا."),
            hierarchy_path="البناء > الفصل 2",
            status=ArticleStatus.EN_VIGUEUR,
            sector="btp",
            doc_kind=DocumentKind.ARTICLE,
        ),
        LegalArticle(
            article_id="CCS-BTP-PTR-1-v1",
            source_id="CCS-BTP",
            article_number=None,
            article_label="جدول العطل",
            text="عطلة سنوية خالصة الأجر.",
            text_normalized=normalize_arabic("عطلة سنوية خالصة الأجر."),
            hierarchy_path="البناء > جدول العطل",
            status=ArticleStatus.EN_VIGUEUR,
            sector="btp",
            doc_kind=DocumentKind.POINTEUR,
        ),
    ]
    out = tmp_path / "ptr_corpus"
    out.mkdir()
    (out / "legal_articles.jsonl").write_text(
        "".join(d.model_dump_json() + "\n" for d in docs), encoding="utf-8"
    )
    monkeypatch.setenv("DS2_CORPUS_DIR", str(out))
    store = load_store()
    assert store is not None

    fake = FakeLocalEncoder()
    monkeypatch.setattr(dense_local, "_override", fake)
    monkeypatch.setattr(rerank, "_override", HighScorer())
    monkeypatch.setenv("DS2_DENSE_LOCAL", "on")
    monkeypatch.setenv("DS2_RERANK", "porte")
    dense_local.build_index(store, fake)

    ranked = bm25.ranked_groups({"query": "congé annuel", "sector": "btp"}, store)
    assert all("-PTR-" not in g for g, _ in ranked)


def test_metrics_records_dense_local_metadata_and_hybrid_filename(
    synthetic_store: CorpusStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeLocalEncoder()
    monkeypatch.setattr(dense_local, "_override", fake)
    monkeypatch.setattr(rerank, "_override", HighScorer())
    monkeypatch.setenv("DS2_DENSE_LOCAL", "on")
    monkeypatch.setenv("DS2_RERANK", "porte")
    dense_local.build_index(synthetic_store, fake)

    golden = {
        "golden_set_version": "test",
        "questions": [
            {
                "id": "F1",
                "kind": "francais",
                "question": "congé annuel banque",
                "sector": "banques",
                "expected": ["CCS-BANQUES-ART-21"],
                "status": "complet",
            },
            {
                "id": "G1",
                "kind": "sujet",
                "question": "منحة النقل",
                "sector": "btp",
                "expected": ["CCS-BTP-ART-2"],
                "status": "complet",
            },
        ],
    }
    report = metrics.evaluate(golden, synthetic_store)
    s = report["summary"]
    assert s["retrieval"] == "hybride local (BM25 + dense local, RRF)"
    assert s["dense_local"]["mode"] == "on"
    assert s["dense_local"]["model"] == fake.model
    assert s["dense_local"]["corpus_sha256"] == dense_local.corpus_sha256(synthetic_store)
    assert metrics.results_name("2026-12-03", s) == (
        f"2026-12-03-hybride-rerank-porte-n{rerank.DEFAULT_N}-min{rerank.DEFAULT_MIN:g}.json"
    )


def test_real_offline_dense_encoder_and_latency(monkeypatch: pytest.MonkeyPatch) -> None:
    _block_network(monkeypatch)
    monkeypatch.delenv("DS2_DENSE_DIR", raising=False)
    monkeypatch.delenv("DS2_CORPUS_DIR", raising=False)
    monkeypatch.setenv("DS2_DENSE_LOCAL", "on")
    store = load_store()
    if store is None:
        pytest.skip("corpus local absent")
    try:
        dense_local.load_index(store)
        dense_local.embedder()
    except dense_local.DenseIndexError as error:
        pytest.skip(f"index dense ou modèle HF local absent : {error}")

    allowed = set(store.groups)
    # Warm up query path once, then measure fresh uncached query encoding + cosine scan
    dense_local.dense_scores("warmup", store, allowed)
    dense_local._query_memo.clear()
    t0 = time.perf_counter()
    scores = dense_local.dense_scores(
        "Combien de jours de congé annuel pour un employé de banque ?", store, allowed
    )
    elapsed = time.perf_counter() - t0
    assert scores
    assert elapsed < 0.15, f"recherche vectorielle trop lente : {elapsed:.4f} s"
