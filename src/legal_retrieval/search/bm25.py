"""Real search on the ingested corpus: article reference + BM25 (Sprint 4 CORE, D26).

    from src.legal_retrieval.search.bm25 import search_live
    search_live(request, load_store())

Order of the answer:
1. articles whose NUMBER is asked ("الفصل 42 مكرر") -> score 1.0, sectoral first;
2. then BM25 on the normalized text (k1 = 1.5, b = 0.75), score / best score.
Filters: sector (an article applies to its sector or to all, sector = null).
top_k counts ARTICLES; every article comes with ALL its versions (D17).
No term in common with the corpus -> [] -> refus SOURCE_MANQUANTE (Citation ou Silence).

Pure Python, no extra dependency, nothing sent outside (confidential corpus).
With Gemini embeddings available (search/embeddings.py, D28), steps 2 becomes the
RRF fusion of the BM25 ranking and the meaning (cosine) ranking; without key, cache
or network it stays BM25 only. The abstention rule (D27) is unchanged.
With DS2_RERANK=ordre (search/rerank.py, default off), a LOCAL cross-encoder re-scores the
top-N of that ranking before the normalization; the D27 rule stays where it is.
With DS2_RERANK=porte, the same re-scoring runs and the D27 rule is replaced by a gate on
the best rerank probability (DS2_RERANK_MIN); an article number asked always answers.
Not yet: worker_category filter (no category metadata per article).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..contract.results import to_result
from ..contract.temporal import (
    EXCLUDED_TEMPORAL_STATUSES,
    evaluate_temporal_applicability,
)
from ..corpus.normalize import normalize_arabic
from ..corpus.registry import REGISTRY
from ..corpus.store import CorpusStore
from . import dense_local, rerank  # light modules: torch/onnx only imported when active
from .embeddings import dense_scores, rrf
from .text import article_refs, terms, without_refs

K1, B = 1.5, 0.75  # usual BM25 values; to tune with the golden set (Recall@10)
# Abstention (D27, golden set 2026-10-14): refuse when the best match is BOTH weak
# (raw < 8.0) AND partial (coverage < 0.5), unless an article number is asked.
# 8.0 lies between the strongest refusable out-of-scope question (7.45) and the
# weakest in-scope one (9.17); coverage protects short complete questions.
MIN_RAW, MIN_COVERAGE = 8.0, 0.5


@dataclass
class Bm25Index:
    """One document per article VERSION; scores are kept per version_group."""

    groups: list[str] = field(default_factory=list)  # version_group of each document
    sectors: list[str | None] = field(default_factory=list)
    articles: list[dict[str, Any]] = field(default_factory=list)
    tfs: list[Counter[str]] = field(default_factory=list)  # term counts per document
    lengths: list[int] = field(default_factory=list)
    df: Counter[str] = field(default_factory=Counter)  # documents containing a term
    avgdl: float = 1.0

    def idf(self, term: str) -> float:
        n, df = len(self.tfs), self.df[term]
        return math.log(1 + (n - df + 0.5) / (df + 0.5))  # always > 0

    def scores(
        self,
        query_terms: list[str],
        allowed_docs: set[int] | None = None,
    ) -> dict[str, float]:
        """BM25 score of every version_group sharing at least one term (max over versions)."""
        best: dict[str, float] = {}
        unique = set(query_terms)
        for doc, tf in enumerate(self.tfs):
            if allowed_docs is not None and doc not in allowed_docs:
                continue
            shared = unique & tf.keys()
            if not shared:
                continue
            norm = K1 * (1 - B + B * self.lengths[doc] / self.avgdl)
            score = sum(self.idf(t) * tf[t] * (K1 + 1) / (tf[t] + norm) for t in shared)
            group = self.groups[doc]
            best[group] = max(best.get(group, 0.0), score)
        return best

    def best_match(
        self,
        query_terms: list[str],
        allowed: set[str],
        allowed_docs: set[int] | None = None,
    ) -> tuple[float, float]:
        """(raw BM25 score, coverage) of the best allowed document.

        coverage = idf weight of the question terms found in that document / idf
        weight of all question terms (0..1). A question sharing ONE rare word with
        an article gets a high raw score but a low coverage (abstention study, D27).
        """
        unique = set(query_terms)
        total = sum(self.idf(t) for t in unique)
        raw, coverage = 0.0, 0.0
        for doc, tf in enumerate(self.tfs):
            if allowed_docs is not None and doc not in allowed_docs:
                continue
            shared = unique & tf.keys()
            if not shared or self.groups[doc] not in allowed:
                continue
            norm = K1 * (1 - B + B * self.lengths[doc] / self.avgdl)
            score = sum(self.idf(t) * tf[t] * (K1 + 1) / (tf[t] + norm) for t in shared)
            if score > raw:
                raw, coverage = score, sum(self.idf(t) for t in shared) / total
        return raw, coverage


def build_index(store: CorpusStore) -> Bm25Index:
    """Index every version of every article (text_normalized when present)."""
    index = Bm25Index()
    for group in sorted(store.groups):
        for article in store.groups[group]:
            words = terms(article.get("text_normalized") or article["text"])
            index.groups.append(group)
            index.sectors.append(article.get("sector"))
            index.articles.append(article)
            index.tfs.append(Counter(words))
            index.lengths.append(len(words))
            index.df.update(set(words))
    index.avgdl = sum(index.lengths) / len(index.lengths) if index.lengths else 1.0
    return index


_cache: tuple[CorpusStore, Bm25Index] | None = None


def index_for(store: CorpusStore) -> Bm25Index:
    """Build the index once per loaded corpus (store is re-loaded after a new ingestion)."""
    global _cache
    if _cache is None or _cache[0] is not store:
        _cache = (store, build_index(store))
    return _cache[1]


def _sector_ok(article_sector: str | None, wanted: str | None) -> bool:
    return wanted is None or article_sector in (None, wanted)


def _citable(store: CorpusStore, group: str) -> bool:
    """D74: a group with a non-citable document (pointeur) never reaches the results.

    Every result carries a citation (schema v0), so leaving it out is the only way
    not to cite it. A corpus older than D74 has no `citable` field -> citable.
    """
    return all(a.get("citable", True) for a in store.groups[group])


def _article_temporally_allowed(
    article: dict[str, Any],
    store: CorpusStore,
    reference_date: str | None,
) -> bool:
    """Exclude only articles proven non-applicable at reference_date.

    Articles with unknown dates (abrogated_date_unknown, effective_date_unknown,
    status_unknown) remain visible with explicit temporal uncertainty flags.
    """
    if reference_date is None:
        return True
    source = store.sources.get(article["source_id"])
    assessment = evaluate_temporal_applicability(article, source, reference_date)
    return assessment.temporal_status not in EXCLUDED_TEMPORAL_STATUSES


def _group_temporally_allowed(
    store: CorpusStore,
    group: str,
    reference_date: str | None,
) -> bool:
    """True when no reference_date is given or at least one version is not excluded."""
    if reference_date is None:
        return True
    return any(_article_temporally_allowed(a, store, reference_date) for a in store.groups[group])


def _allowed_scope(
    index: Bm25Index,
    store: CorpusStore,
    sector: str | None,
    reference_date: str | None,
) -> tuple[set[str], set[int] | None]:
    """Allowed version_groups (and eligible doc indices when reference_date is set)."""
    if reference_date is None:
        allowed = {g for g, s in zip(index.groups, index.sectors, strict=True)
                   if _sector_ok(s, sector) and _citable(store, g)}
        return allowed, None
    allowed_docs = {
        doc
        for doc, (g, s, art) in enumerate(
            zip(index.groups, index.sectors, index.articles, strict=True)
        )
        if _sector_ok(s, sector)
        and _citable(store, g)
        and _article_temporally_allowed(art, store, reference_date)
    }
    allowed = {index.groups[doc] for doc in allowed_docs}
    return allowed, allowed_docs


def named_sources(question: str) -> list[str]:
    """Sources named in the question ("الاتفاقية الإطارية" -> CC-CADRE), registry keywords."""
    text = normalize_arabic(question)
    return [e.source_id for e in REGISTRY if normalize_arabic(e.keyword) in text]


def _exact_groups(
    store: CorpusStore,
    question: str,
    sector: str | None,
    reference_date: str | None = None,
) -> list[str]:
    """Groups whose article number is asked, sectoral sources before general ones.

    When the question names a convention that HAS this article ("الفصل 39 من
    الاتفاقية الإطارية"), only that convention's article is kept.
    """
    found: list[str] = []
    for number, suffix in article_refs(question):
        pattern = re.compile(rf"-ART-{re.escape(number)}{suffix}(-DUP\d+)?$")
        for group in sorted(store.groups):
            article = store.groups[group][0]
            if (
                pattern.search(group)
                and _sector_ok(article.get("sector"), sector)
                and _citable(store, group)
                and _group_temporally_allowed(store, group, reference_date)
                and group not in found
            ):
                found.append(group)
    named = named_sources(question)
    in_named = [g for g in found if store.groups[g][0]["source_id"] in named]
    if in_named:
        return in_named
    sectors = {g: store.groups[g][0].get("sector") for g in found}
    return sorted(found, key=lambda g: sectors[g] is None)  # stable: sectoral first


Reorder = Callable[[str, list[tuple[str, float]], CorpusStore], list[tuple[str, float]]]


def ranked_groups(request: dict[str, Any], store: CorpusStore) -> list[tuple[str, float]]:
    """(version_group, score in [0, 1]) best first, filters applied, not yet cut to top_k."""
    # the flag is the FIRST test: off -> the delivered path with its defaults, nothing more
    # (proved by tests/fixtures/ranked_groups_off.json, frozen before the reranker existed)
    if not rerank.enabled():
        return _ranked(request, store)
    if rerank.config().mode == "ordre":
        return _ranked(request, store, reorder=_reorder)  # "ordre": the D27 gate stays as is
    return _ranked_porte(request, store)  # "porte": D27 replaced by the rerank gate


def ranked_ungated(request: dict[str, Any], store: CorpusStore) -> list[tuple[str, float]]:
    """Re-scored candidates WITHOUT any gate (neither D27 nor the rerank threshold).

    Used by the rerank gate itself, by top_signals and by the measure (rank a question
    would get if it were answered); the pairs are memoised, the model runs once.
    """
    return _ranked(request, store, reorder=_reorder, gate=False)


def _ranked_porte(request: dict[str, Any], store: CorpusStore) -> list[tuple[str, float]]:
    """Mode "porte": answer if an article number is asked, or if the best re-scored
    candidate reaches DS2_RERANK_MIN; else [] (refusal). MIN_RAW / MIN_COVERAGE unused."""
    ranked = ranked_ungated(request, store)
    if _exact_groups(store, request["query"], request.get("sector"), request.get("reference_date")):
        return ranked  # article number asked: always answers, exact articles first (unchanged)
    best = _rerank_top(request, store)  # best probability of a NON-exact candidate
    if best is None or best < rerank.config().min_score:
        return []  # no candidate at all, or none relevant enough: Citation ou Silence
    return ranked


def _reorder(question: str, candidates: list[tuple[str, float]],
             store: CorpusStore) -> list[tuple[str, float]]:
    """Re-score the top-N candidates with the cross-encoder; beyond N, keep the order.

    In : (group, fused score) best first, article numbers already left out (never re-scored).
    Out: the N first re-sorted with their probability, then the others in their previous
    order, scaled under the lowest probability so the list stays decreasing; the caller
    then divides by the first score, as for BM25 / RRF -> every score lands in [0, 1].
    """
    n = rerank.config().n  # read once: the same N for the cut and the tail
    head, tail = candidates[:n], candidates[n:]
    if not head:
        return candidates
    scored = [(g, max(p, 1e-12))  # > 0: the caller divides by the first one
              for g, p in rerank.rerank(question, [g for g, _ in head], store)]
    floor, first = scored[-1][1], (tail[0][1] if tail else 1.0) or 1.0
    return scored + [(g, floor * s / first) for g, s in tail]  # tail: <= floor, same order


def _stage1_dense(question: str, store: CorpusStore, allowed: set[str]) -> dict[str, float] | None:
    """Local offline dense scores when DS2_DENSE_LOCAL=on, else optional D28 Gemini cache."""
    if dense_local.enabled():
        return dense_local.dense_scores(question, store, allowed)
    return dense_scores(question, store, allowed)


def _ranked(request: dict[str, Any], store: CorpusStore, *, reorder: Reorder | None = None,
            gate: bool = True) -> list[tuple[str, float]]:
    """The delivered ranking; `reorder` (rerank) runs after the fusion, before normalization.

    gate=False skips the D27 refusal: used through ranked_ungated() by the "porte" mode
    (which applies its own gate) and by the measure; off / ordre always keep gate=True.
    """
    question = request["query"]
    sector = request.get("sector")
    reference_date = request.get("reference_date")
    ranked = [(g, 1.0) for g in _exact_groups(store, question, sector, reference_date)]
    index = index_for(store)
    # sector, citable (D74) AND temporal filter: BM25, dense and abstention all read this scope
    allowed, allowed_docs = _allowed_scope(index, store, sector, reference_date)
    query_terms = terms(without_refs(question))
    if dense_local.enabled():  # validate index/model upfront: never hide DenseIndexError behind a gate
        dense_local.load_index(store)
        dense_local.embedder()
    if gate and not ranked:  # no article number asked: Citation ou Silence on weak AND partial matches
        raw, coverage = index.best_match(query_terms, allowed, allowed_docs=allowed_docs)
        if raw < MIN_RAW and coverage < MIN_COVERAGE:
            return []
    exact = dict(ranked)
    bm25 = {
        g: s
        for g, s in index.scores(query_terms, allowed_docs=allowed_docs).items()
        if g in allowed and g not in exact
    }
    # ties broken by id so that the same question always gives the same order
    by_bm25 = sorted(bm25.items(), key=lambda item: (-item[1], item[0]))
    dense = _stage1_dense(without_refs(question), store, allowed)  # None = BM25 only
    if dense:  # Stage-1 hybrid: fuse the word ranking and the meaning ranking via RRF
        by_dense = [g for g, _ in sorted(dense.items(), key=lambda item: (-item[1], item[0]))
                    if g not in exact]
        fused = rrf([[g for g, _ in by_bm25], by_dense])
        if reorder is not None and fused:  # rerank hook: after the fusion, before normalizing
            fused = reorder(question, fused, store)
        top = fused[0][1] if fused else 1.0
        return ranked + [(g, round(s / top, 4)) for g, s in fused]
    if by_bm25:
        if reorder is not None:  # rerank hook (BM25 only): same place, before normalizing
            by_bm25 = reorder(question, by_bm25, store)
        top = by_bm25[0][1]
        ranked += [(g, round(s / top, 4)) for g, s in by_bm25]
    return ranked


def top_signals(request: dict[str, Any], store: CorpusStore) -> dict[str, Any]:
    """Signals of the best BM25 match, for the abstention study (evaluation/metrics.py).

    The normalized score is always 1.0 for the first result, so it cannot decide
    "nothing relevant": the raw score and the coverage can (threshold, D27).
    """
    question = request["query"]
    sector = request.get("sector")
    reference_date = request.get("reference_date")
    index = index_for(store)
    allowed, allowed_docs = _allowed_scope(index, store, sector, reference_date)
    raw, coverage = index.best_match(
        terms(without_refs(question)), allowed, allowed_docs=allowed_docs
    )
    dense = _stage1_dense(without_refs(question), store, allowed)
    return {"raw": raw, "coverage": coverage,
            "cosine": max(dense.values()) if dense else None,  # D28 / local dense signal
            "rerank_top": _rerank_top(request, store) if rerank.enabled() else None,
            "number_asked": bool(_exact_groups(store, question, sector, reference_date))}


def _rerank_top(request: dict[str, Any], store: CorpusStore) -> float | None:
    """Best cross-encoder probability among the re-scored candidates (None = no candidate).

    Computed WITHOUT the D27 gate, so a refused question still gets a value for the
    abstention study; the pairs come from the memo of rerank.probabilities when the
    search already scored them.
    """
    exact = set(
        _exact_groups(store, request["query"], request.get("sector"), request.get("reference_date"))
    )
    ranked = ranked_ungated(request, store)
    best = next((g for g, _ in ranked if g not in exact), None)  # article numbers: not re-scored
    if best is None:
        return None
    return rerank.probabilities(request["query"], [rerank.text_of(store, best)])[0]


def search_live(request: dict[str, Any], store: CorpusStore) -> list[dict[str, Any]]:
    """Result items of the response: top_k articles, each with all its versions."""
    reference_date = request.get("reference_date")
    results: list[dict[str, Any]] = []
    for group, score in ranked_groups(request, store)[: request.get("top_k", 10)]:
        results += [
            to_result(a, store, score, reference_date=reference_date)
            for a in store.find_group(group)
        ]
    return results

