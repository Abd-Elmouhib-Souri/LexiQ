"""Measure the real DS2 search on the golden set (D27): Recall@k, MRR, abstention.

    python -m src.legal_retrieval.evaluation.metrics            # print + save results/<date>.json
    python -m src.legal_retrieval.evaluation.metrics --no-save
    python -m src.legal_retrieval.evaluation.metrics --no-save --check-regression
    python -m src.legal_retrieval.evaluation.metrics --no-save --baseline <path.json>
    python -m src.legal_retrieval.evaluation.metrics --rerank ordre [--rerank-n 50]   # after
    python -m src.legal_retrieval.evaluation.metrics --rerank porte [--rerank-min 0.03]

- Recall@k : share of in-scope questions with AT LEAST ONE expected article in
  the first k articles (target Recall@10 >= 88 %, spec §8.4).
- MRR      : mean of 1 / rank of the first expected article (0 if absent).
- Abstention : share of out-of-scope questions answered by a refusal (target >= 85 %).
- Regression gate : --check-regression (or --baseline <path>) compares the current run to
  the latest relevant baseline on key metrics and exits with code 1 when >= 2 metrics
  regress (spec §8.4).
- Threshold study : the first result always has a normalized score of 1.0, so only
  the RAW BM25 score can say "nothing relevant". For each candidate threshold t
  (questions without article number and raw < t would be refused) we show the
  Recall@10 kept and the abstention reached -> the value to fix in bm25.py.
- Rerank (search/rerank.py): --rerank off|ordre runs the same golden set without / with
  the local cross-encoder; summary["rerank"] says what really ran (mode, model, revision,
  N, seconds per question) and the results file is suffixed, so before and after coexist.
  With --rerank porte, rerank_study replays the gate for a series of DS2_RERANK_MIN values
  (abstention, Recall@10 kept, in-scope questions refused), like threshold_study for raw.
Only ids, ranks and scores are printed: no article text (NDA).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..contract.handler import CONTRACT_VERSION, handle
from ..corpus.store import CorpusStore, load_store
from ..search import dense_local, rerank
from ..search.bm25 import index_for, ranked_ungated, top_signals

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "golden_set_retrieval.v0.json"
RESULTS = HERE / "results"
CORE_KINDS = ("sujet", "numero")  # headline scope of the v0 (dialect / French reported apart)
OUT_OF_SCOPE = "hors_perimetre"
# rerank_study: values of DS2_RERANK_MIN replayed (plus one just above each out-of-scope value)
RERANK_THRESHOLDS = (0.0, 0.001, 0.003, 0.01, 0.03, 0.05, 0.1, 0.2, 0.24, 0.3, 0.5)
# Regression gate defaults (spec §8.4)
LATENCY_TOLERANCE_RATIO = 0.20  # +20 % increase vs baseline counts as latency regression
LATENCY_MAX_S = 4.0  # absolute P95 latency ceiling (seconds)
REGRESSION_FAIL_THRESHOLD = 2  # exit non-zero as soon as >= 2 metrics regress
_METRIC_EPS = 1e-9


def load_golden(path: Path = GOLDEN) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _matches_target(result: dict[str, Any], target: str) -> bool:
    return bool(result.get("article_id") == target or result.get("version_group") == target)


def _check_temporal(response: dict[str, Any], expected_temporal: dict[str, Any]) -> bool:
    """Verify temporal expectations for a dated golden-set question."""
    expected_status = expected_temporal.get("expected_status")
    if expected_status is not None and response["status"] != expected_status:
        return False
    results: list[dict[str, Any]] = response.get("results") or []
    for target in expected_temporal.get("applicable_article_ids") or []:
        if not any(
            _matches_target(r, target) and r.get("applicable_at_reference_date") is True
            for r in results
        ):
            return False
    for target in expected_temporal.get("excluded_article_ids") or []:
        if any(
            _matches_target(r, target) and r.get("applicable_at_reference_date") is True
            for r in results
        ):
            return False
    expected_statuses = expected_temporal.get("expected_temporal_status")
    if isinstance(expected_statuses, dict):
        for target, wanted in expected_statuses.items():
            if not any(
                _matches_target(r, target) and r.get("temporal_status") == wanted
                for r in results
            ):
                return False
    return True


def run_question(item: dict[str, Any], store: CorpusStore) -> dict[str, Any]:
    """One question through the REAL handler; rank of the first expected article."""
    reference_date = item.get("reference_date")
    request: dict[str, Any] = {
        "contract_version": CONTRACT_VERSION,
        "request_id": f"golden-{item['id']}",
        "query": item["question"],
        "sector": item.get("sector"),
        "reference_date": reference_date,
        "top_k": 10,
    }
    t_start = time.perf_counter()
    response = handle(request)
    latency_s = time.perf_counter() - t_start
    groups: list[str] = []  # article order (each article may come with several versions)
    for result in response["results"]:
        if result["version_group"] not in groups:
            groups.append(result["version_group"])
    ranks = [groups.index(g) + 1 for g in item["expected"] if g in groups]
    # Rang de CHAQUE source attendue, pas seulement de la première trouvée : sans
    # cela une question qui en attend huit est comptée réussie dès qu'une sort.
    ranks_par_source = {g: (groups.index(g) + 1 if g in groups else None)
                        for g in item["expected"]}
    signals = top_signals(request, store)
    # porte: rank the expected article WOULD have if the gate let the question through, so
    # that rerank_study can replay thresholds below the one of this run (pairs memoised)
    rank_ungated = None
    if rerank.config().mode == "porte":
        ungated = [g for g, _ in ranked_ungated(request, store)]
        found = [ungated.index(g) + 1 for g in item["expected"] if g in ungated]
        rank_ungated = min(found) if found else None
    expected_temporal = item.get("expected_temporal")
    temporal_ok: bool | None = None
    if reference_date is not None and isinstance(expected_temporal, dict):
        temporal_ok = _check_temporal(response, expected_temporal)
    return {"id": item["id"], "kind": item["kind"], "mode": response["mode"],
            "status": response["status"], "rank": min(ranks) if ranks else None,
            "ranks": ranks_par_source,
            "top1": groups[0] if groups else None, "raw_top": round(signals["raw"], 3),
            "coverage": round(signals["coverage"], 3),
            "cosine": None if signals["cosine"] is None else round(signals["cosine"], 3),
            # best cross-encoder probability (None = rerank off, or no candidate)
            "rerank_top": (None if signals["rerank_top"] is None
                           else round(signals["rerank_top"], 4)),
            "rank_ungated": rank_ungated,  # None outside "porte"
            "latency_s": round(latency_s, 4),
            "reference_date": reference_date,
            "temporal_ok": temporal_ok,
            "article_number_asked": signals["number_asked"], "expected": item["expected"]}


def _percentile(values: list[float], p: float) -> float | None:
    """Linear-interpolated percentile for p in [0, 100] (None when empty)."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    idx = (p / 100.0) * (len(ordered) - 1)
    lo = math.floor(idx)
    hi = min(lo + 1, len(ordered) - 1)
    frac = idx - lo
    return ordered[lo] * (1.0 - frac) + ordered[hi] * frac


def latency_stats(rows: list[dict[str, Any]], cold_start_s: float = 0.0) -> dict[str, float | None]:
    """Compute mean, P50 and P95 per-question latencies (excluding cold start)."""
    latencies = [float(r["latency_s"]) for r in rows if r.get("latency_s") is not None]
    p50 = _percentile(latencies, 50.0)
    p95 = _percentile(latencies, 95.0)
    return {
        "cold_start_s": round(cold_start_s, 4),
        "latency_mean_s": round(sum(latencies) / len(latencies), 4) if latencies else None,
        "latency_p50_s": round(p50, 4) if p50 is not None else None,
        "latency_p95_s": round(p95, 4) if p95 is not None else None,
    }


def _recall(rows: list[dict[str, Any]], k: int) -> float | None:
    return sum(1 for r in rows if r["rank"] and r["rank"] <= k) / len(rows) if rows else None


def _source_of(group: str) -> str:
    """ "CCS-ASSURANCE-ART-12" -> "CCS-ASSURANCE". Le préfixe identifie le texte."""
    for separateur in ("-ART-", "-ANX-", "-SEC-"):
        if separateur in group:
            return group.split(separateur)[0]
    return group


def _coverage(rows: list[dict[str, Any]], k: int) -> float | None:
    """Part MOYENNE des sources attendues retrouvées dans les k premiers.

    Égale à recall@k pour une question mono-source. Plus basse dès qu'une
    question attend plusieurs conventions et qu'on n'en rend qu'une partie.
    Les anciens fichiers de résultats n'ont pas le champ "ranks" : ils sont
    ignorés plutôt que comptés à zéro, pour ne pas fabriquer une fausse baisse.
    """
    parts = [sum(1 for rang in r["ranks"].values() if rang and rang <= k) / len(r["ranks"])
             for r in rows if r.get("ranks")]
    return sum(parts) / len(parts) if parts else None


def _multi_source(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Les questions dont les sources attendues relèvent de plusieurs textes."""
    return [r for r in rows
            if len({_source_of(g) for g in (r.get("ranks") or {})}) > 1]


def temporal_accuracy(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Share of dated golden questions passing temporal expectations (target >= 90 %)."""
    dated = [r for r in rows if r.get("temporal_ok") is not None]
    if not dated:
        return {
            "n": 0,
            "accuracy": None,
            "note": "en attente des questions datées DS4",
        }
    passed = sum(1 for r in dated if r["temporal_ok"])
    return {
        "n": len(dated),
        "passed": passed,
        "accuracy": passed / len(dated),
        "target": 0.90,
        "failed": [r["id"] for r in dated if not r["temporal_ok"]],
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Headline metrics, per kind, and the abstention threshold study."""
    in_scope = [r for r in rows if r["kind"] != OUT_OF_SCOPE]
    core = [r for r in in_scope if r["kind"] in CORE_KINDS]
    outside = [r for r in rows if r["kind"] == OUT_OF_SCOPE]
    kinds = sorted({r["kind"] for r in in_scope})
    summary: dict[str, Any] = {
        "n_questions": len(rows),
        "core": {"n": len(core),
                 **{f"recall@{k}": _recall(core, k) for k in (1, 3, 5, 10)},
                 **{f"coverage@{k}": _coverage(core, k) for k in (1, 3, 5, 10)},
                 "mrr": (sum(1 / r["rank"] for r in core if r["rank"]) / len(core)) if core else None},
        "per_kind_recall@10": {k: _recall([r for r in in_scope if r["kind"] == k], 10)
                               for k in kinds},
        "abstention": (sum(r["status"] == "refus" for r in outside) / len(outside)
                       if outside else None),
        "temporal_accuracy": temporal_accuracy(rows),
        "false_refusals": [r["id"] for r in in_scope if r["status"] == "refus"],
        "missed@10": [r["id"] for r in core if not (r["rank"] and r["rank"] <= 10)],
    }
    # Le sous-ensemble où rappel et couverture divergent : c'est là que se juge la
    # capacité à rendre TOUTES les sources applicables, et pas une seule d'entre elles.
    multi = _multi_source(core)
    summary["multi_source"] = {
        "n": len(multi),
        "ids": [r["id"] for r in multi],
        **{f"coverage@{k}": _coverage(multi, k) for k in (1, 3, 5, 10)},
        "recall@10": _recall(multi, 10),
    }
    summary["threshold_study"] = threshold_study(core, outside, "raw_top")
    summary["coverage_study"] = threshold_study(core, outside, "coverage")
    summary["retrieval"] = "hybride (BM25 + embeddings, RRF)" if any(
        r["cosine"] is not None for r in rows) else "BM25 seul"
    if summary["retrieval"].startswith("hybride"):  # D28: same study on the meaning signal
        summary["cosine_study"] = threshold_study(core, outside, "cosine")
    return summary


def threshold_study(core: list[dict[str, Any]], outside: list[dict[str, Any]],
                    signal: str = "raw_top") -> list[dict[str, Any]]:
    """Recall@10 / abstention if questions without number and <signal> < t were refused.

    signal = "raw_top" (raw BM25 score), "coverage" (share of the question found) or
    "cosine" (best meaning similarity, D28 ; a missing value counts as 0).
    """
    def value(r: dict[str, Any]) -> float:
        return r[signal] if r[signal] is not None else 0.0

    def refused(r: dict[str, Any], t: float) -> bool:
        return r["status"] == "refus" or (not r["article_number_asked"] and value(r) < t)

    # candidates: just above each out-of-scope value (refuses that question) + 0
    candidates = sorted({0.0, *(round(value(r) + 0.001, 3) for r in outside)})
    study = []
    for t in candidates:
        kept = [r for r in core if not refused(r, t)]
        study.append({
            "threshold": t,
            "recall@10": (sum(1 for r in kept if r["rank"] and r["rank"] <= 10) / len(core)
                          if core else None),
            "abstention": (sum(refused(r, t) for r in outside) / len(outside)) if outside else None,
            "core_refused": [r["id"] for r in core if refused(r, t)],
        })
    return study


def rerank_study(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Gate "porte" replayed for several DS2_RERANK_MIN values t (no model run: stored rows).

    A question is refused at t when no article number is asked and its best rerank
    probability is missing (no candidate) or < t, the rule of bm25._ranked_porte. Recall@10
    uses rank_ungated, the rank it gets when let through: t below the run's own threshold
    is measured as well as above it.
    """
    in_scope = [r for r in rows if r["kind"] != OUT_OF_SCOPE]
    core = [r for r in in_scope if r["kind"] in CORE_KINDS]
    outside = [r for r in rows if r["kind"] == OUT_OF_SCOPE]

    def refused(r: dict[str, Any], t: float) -> bool:
        return not r["article_number_asked"] and (r["rerank_top"] is None or r["rerank_top"] < t)

    # fixed series + just above each out-of-scope value (the point that refuses it)
    candidates = sorted({*RERANK_THRESHOLDS,
                         *(round(r["rerank_top"] + 0.0001, 4) for r in outside
                           if r["rerank_top"] is not None)})
    study = []
    for t in candidates:
        kept = [r for r in core if not refused(r, t)]
        study.append({
            "threshold": t,
            "recall@10": (sum(1 for r in kept if r["rank_ungated"] and r["rank_ungated"] <= 10)
                          / len(core)) if core else None,
            "abstention": (sum(refused(r, t) for r in outside) / len(outside)) if outside else None,
            "in_scope_refused": [r["id"] for r in in_scope if refused(r, t)],
        })
    return study


def evaluate(golden: dict[str, Any], store: CorpusStore) -> dict[str, Any]:
    complete = [q for q in golden["questions"] if q["status"] == "complet"]
    config = rerank.config()  # read once: the whole run uses the same mode and N
    dense_cfg = dense_local.config()
    index_for(store)  # warm BM25 index once before measuring per-question latencies
    cold_start_s = 0.0
    if dense_cfg.mode == "on":
        t_dense = time.perf_counter()
        dense_local.load_index(store)
        dense_local.embedder()
        cold_start_s += time.perf_counter() - t_dense
    if config.mode != "off":  # flag on: the model must load NOW (RerankError, never a silent off)
        t_cold = time.perf_counter()
        rerank.scorer()
        cold_start_s += time.perf_counter() - t_cold
    start = time.perf_counter()
    rows = [run_question(q, store) for q in complete]
    elapsed = time.perf_counter() - start
    if any(r["mode"] != "live" for r in rows):
        raise SystemExit("La mesure doit tourner en mode live (corpus ingéré).")
    # rerank or dense on: an "erreur" means it could not run -> never record a partial run
    if (config.mode != "off" or dense_cfg.mode == "on") and any(r["status"] == "erreur" for r in rows):
        raise SystemExit("Réponse « erreur » pendant la mesure : rien n'est enregistré.")
    summary = summarize(rows)
    if dense_cfg.mode == "on":
        summary["retrieval"] = "hybride local (BM25 + dense local, RRF)"
    lat = latency_stats(rows, cold_start_s=cold_start_s)
    summary["latency"] = lat
    used_dense = dense_local.embedder() if dense_cfg.mode == "on" else None
    summary["dense_local"] = {
        "mode": dense_cfg.mode,
        "model": used_dense.model if used_dense else None,
        "revision": used_dense.revision if used_dense else None,
        "corpus_sha256": dense_local.corpus_sha256(store) if used_dense else None,
    }
    # what REALLY ran: a measure "with rerank" is only trusted if this block says so
    used = rerank.scorer() if config.mode != "off" else None
    summary["rerank"] = {"mode": config.mode,
                         "backend": config.backend if used else None,
                         "model": used.model if used else None,
                         "revision": used.revision if used else None,
                         "n": config.n if used else None,
                         "max_windows": config.max_windows if used else None,
                         # porte only: the DS2_RERANK_MIN this run refused with
                         "min": config.min_score if config.mode == "porte" else None,
                         "seconds_per_question": round(elapsed / len(rows), 3) if rows else None,
                         **lat}
    if config.mode == "porte":  # the D27 studies above stay; this one is for the new gate
        summary["rerank_study"] = rerank_study(rows)
    return {"golden_set_version": golden["golden_set_version"],
            "date": datetime.now(UTC).date().isoformat(),
            "skipped_a_completer": [q["id"] for q in golden["questions"]
                                    if q["status"] != "complet"],
            "targets": golden.get("targets"), "summary": summary, "rows": rows}


def results_name(date: str, summary: dict[str, Any]) -> str:
    """<date>.json without rerank (unchanged), <date>-rerank-ordre-n50.json with it,
    <date>-hybride-rerank-porte-n30-min0.24.json with local hybrid Stage-1."""
    dense_info = summary.get("dense_local") or {}
    hybrid_prefix = "-hybride" if dense_info.get("mode") == "on" else ""
    info = summary.get("rerank") or {}
    if info.get("mode", "off") == "off":
        return f"{date}{hybrid_prefix}.json"
    suffix = f"-min{info['min']:g}" if info["mode"] == "porte" else ""
    return f"{date}{hybrid_prefix}-rerank-{info['mode']}-n{info['n']}{suffix}.json"


def _pct(x: float | None) -> str:
    return "  -  " if x is None else f"{100 * x:5.1f} %"


@dataclass(frozen=True)
class MetricCheck:
    """Comparison of a single key metric against a baseline run."""

    name: str
    baseline: float | None
    current: float | None
    delta: float | None
    regressed: bool
    status: str
    unit: str  # "pct" | "float" | "seconds"


@dataclass(frozen=True)
class RegressionReport:
    """Result of comparing a run against a reference baseline (spec §8.4)."""

    baseline_path: Path
    checks: list[MetricCheck]

    @property
    def regressions(self) -> list[MetricCheck]:
        return [c for c in self.checks if c.regressed]

    @property
    def n_regressions(self) -> int:
        return len(self.regressions)

    @property
    def failed(self) -> bool:
        return self.n_regressions >= REGRESSION_FAIL_THRESHOLD


def find_default_baseline(
    results_dir: Path = RESULTS,
    exclude: Path | None = None,
) -> Path:
    """Pick the latest relevant baseline JSON in results_dir.

    Priority:
      1. Latest default hybrid+rerank-porte run (`*-hybride-rerank-porte-*.json`)
      2. Latest hybrid run (`*-hybride*.json`)
      3. Latest rerank-porte run (`*-rerank-porte-*.json`)
      4. Latest JSON file in `results_dir`
    """
    if not results_dir.is_dir():
        raise SystemExit(f"Dossier baseline introuvable : {results_dir}")
    excluded = exclude.resolve() if exclude is not None else None
    files = sorted(
        (p for p in results_dir.glob("*.json") if excluded is None or p.resolve() != excluded),
        key=lambda p: p.name,
        reverse=True,
    )
    if not files:
        raise SystemExit(f"Aucun fichier baseline trouvé dans {results_dir}")
    for predicate in (
        lambda name: "-hybride-rerank-porte-" in name,
        lambda name: "-hybride" in name,
        lambda name: "-rerank-porte-" in name,
    ):
        matches = [p for p in files if predicate(p.name)]
        if matches:
            return matches[0]
    return files[0]


def _extract_core_metric(summary: dict[str, Any], *keys: str) -> float | None:
    core = summary.get("core") or {}
    for key in keys:
        val = core.get(key)
        if val is not None:
            return float(val)
    return None


def _extract_abstention(summary: dict[str, Any]) -> float | None:
    val = summary.get("abstention")
    if val is None:
        val = (summary.get("hors_perimetre") or {}).get("abstention_rate")
    return None if val is None else float(val)


def _extract_temporal(summary: dict[str, Any]) -> tuple[int, float | None]:
    ta = summary.get("temporal_accuracy") or {}
    n = int(ta.get("n") or 0)
    acc = ta.get("accuracy")
    if n <= 0 or acc is None:
        return 0, None
    return n, float(acc)


def _extract_latency_p95(summary: dict[str, Any]) -> float | None:
    val = (summary.get("latency") or {}).get("latency_p95_s")
    if val is None:
        val = (summary.get("rerank") or {}).get("latency_p95_s")
    return None if val is None else float(val)


def _check_higher_is_better(
    name: str,
    base_val: float | None,
    curr_val: float | None,
    unit: str,
) -> MetricCheck:
    if base_val is None or curr_val is None:
        return MetricCheck(name, base_val, curr_val, None, False, "IGNORÉ", unit)
    delta = curr_val - base_val
    regressed = curr_val < base_val - _METRIC_EPS
    return MetricCheck(
        name,
        base_val,
        curr_val,
        delta,
        regressed,
        "RÉGRESSION" if regressed else "OK",
        unit,
    )


def compare_to_baseline(
    current: dict[str, Any],
    baseline: dict[str, Any],
    baseline_path: Path,
    *,
    latency_tol_ratio: float = LATENCY_TOLERANCE_RATIO,
    latency_max_s: float = LATENCY_MAX_S,
) -> RegressionReport:
    """Compare key metrics between current run and baseline (spec §8.4)."""
    curr_s: dict[str, Any] = current.get("summary", current)
    base_s: dict[str, Any] = baseline.get("summary", baseline)

    checks: list[MetricCheck] = [
        _check_higher_is_better(
            "core.recall_at_10",
            _extract_core_metric(base_s, "recall@10", "recall_at_10"),
            _extract_core_metric(curr_s, "recall@10", "recall_at_10"),
            "pct",
        ),
        _check_higher_is_better(
            "core.mrr",
            _extract_core_metric(base_s, "mrr"),
            _extract_core_metric(curr_s, "mrr"),
            "float",
        ),
        _check_higher_is_better(
            "hors_perimetre.abstention_rate",
            _extract_abstention(base_s),
            _extract_abstention(curr_s),
            "pct",
        ),
    ]

    base_t_n, base_t_acc = _extract_temporal(base_s)
    curr_t_n, curr_t_acc = _extract_temporal(curr_s)
    if base_t_n > 0 and curr_t_n > 0 and base_t_acc is not None and curr_t_acc is not None:
        checks.append(
            _check_higher_is_better("temporal_accuracy.accuracy", base_t_acc, curr_t_acc, "pct")
        )
    else:
        checks.append(
            MetricCheck(
                "temporal_accuracy.accuracy",
                base_t_acc,
                curr_t_acc,
                None,
                False,
                "IGNORÉ (n=0)",
                "pct",
            )
        )

    base_p95 = _extract_latency_p95(base_s)
    curr_p95 = _extract_latency_p95(curr_s)
    if curr_p95 is None:
        checks.append(
            MetricCheck("latency.latency_p95_s", base_p95, curr_p95, None, False, "IGNORÉ", "seconds")
        )
    else:
        exceeded_cap = curr_p95 > latency_max_s + _METRIC_EPS
        exceeded_tol = (
            base_p95 is not None
            and base_p95 > 0.0
            and curr_p95 > base_p95 * (1.0 + latency_tol_ratio) + _METRIC_EPS
        )
        regressed = exceeded_cap or exceeded_tol
        delta = None if base_p95 is None else curr_p95 - base_p95
        checks.append(
            MetricCheck(
                "latency.latency_p95_s",
                base_p95,
                curr_p95,
                delta,
                regressed,
                "RÉGRESSION" if regressed else "OK",
                "seconds",
            )
        )

    return RegressionReport(baseline_path=baseline_path, checks=checks)


def _fmt_metric_val(value: float | None, unit: str) -> str:
    if value is None:
        return "-"
    if unit == "pct":
        return f"{100 * value:.1f} %"
    if unit == "seconds":
        return f"{value:.2f} s"
    return f"{value:.3f}"


def _fmt_metric_delta(delta: float | None, unit: str) -> str:
    if delta is None:
        return "-"
    if unit == "pct":
        return f"{100 * delta:+.1f} %"
    if unit == "seconds":
        return f"{delta:+.2f} s"
    return f"{delta:+.3f}"


def format_regression_table(report: RegressionReport) -> str:
    """Format a clear regression comparison table and §8.4 verdict."""
    lines = [
        f"Contrôle de régression (baseline : {report.baseline_path.name})",
        f"{'Métrique':<32} | {'Baseline':>9} | {'Courant':>9} | {'Delta':>9} | Statut",
        f"{'-' * 32}-+-{'-' * 9}-+-{'-' * 9}-+-{'-' * 9}-+-{'-' * 14}",
    ]
    for check in report.checks:
        b_str = _fmt_metric_val(check.baseline, check.unit)
        c_str = _fmt_metric_val(check.current, check.unit)
        d_str = _fmt_metric_delta(check.delta, check.unit)
        lines.append(
            f"{check.name:<32} | {b_str:>9} | {c_str:>9} | {d_str:>9} | {check.status}"
        )
    reg_names = ", ".join(c.name for c in report.regressions)
    if report.n_regressions == 0:
        lines.append("Verdict : OK (0 régression)")
    elif not report.failed:
        lines.append(
            f"Verdict : AVERTISSEMENT ({report.n_regressions} régression isolée : "
            f"{reg_names} — seuil bloquant = {REGRESSION_FAIL_THRESHOLD}, §8.4)"
        )
    else:
        lines.append(
            f"Verdict : ÉCHEC ({report.n_regressions} régressions >= "
            f"{REGRESSION_FAIL_THRESHOLD} : {reg_names} — blocage §8.4)"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DS2 golden set metrics")
    parser.add_argument("--no-save", action="store_true")
    # not given -> DS2_RERANK from the environment (itself "porte" by default)
    parser.add_argument("--rerank", choices=rerank.MODES,
                        help="local cross-encoder: off | ordre | porte")
    parser.add_argument("--rerank-n", type=int, help=f"candidates re-scored (default {rerank.DEFAULT_N})")
    parser.add_argument("--rerank-min", type=float,
                        help=f"porte: refusal threshold (default {rerank.DEFAULT_MIN})")
    parser.add_argument("--rerank-max-windows", type=int,
                        help=f"max windows per doc (default {rerank.MAX_WINDOWS_PER_DOC})")
    parser.add_argument("--dense-local", choices=dense_local.MODES,
                        help="local dense Stage-1 retrieval: off | on")
    parser.add_argument("--baseline", type=Path, default=None,
                        help="fichier baseline JSON à comparer (active la porte de régression)")
    parser.add_argument("--check-regression", action="store_true",
                        help="compare au dernier baseline pertinent (exit 1 si >= 2 régressions)")
    args = parser.parse_args(argv)
    # the search reads its flag from the environment: set it for THIS process only
    if args.rerank:
        os.environ["DS2_RERANK"] = args.rerank
    if args.rerank_n is not None:
        os.environ["DS2_RERANK_N"] = str(args.rerank_n)
    if args.rerank_min is not None:
        os.environ["DS2_RERANK_MIN"] = str(args.rerank_min)
    if args.rerank_max_windows is not None:
        os.environ["DS2_RERANK_MAX_WINDOWS"] = str(args.rerank_max_windows)
    if args.dense_local:
        os.environ["DS2_DENSE_LOCAL"] = args.dense_local

    baseline_path: Path | None = None
    baseline_data: dict[str, Any] | None = None
    if args.baseline is not None or args.check_regression:
        baseline_path = args.baseline if args.baseline is not None else find_default_baseline(RESULTS)
        if not baseline_path.is_file():
            raise SystemExit(f"Baseline introuvable : {baseline_path}")
        baseline_data = json.loads(baseline_path.read_text(encoding="utf-8"))

    store = load_store()
    if store is None:
        raise SystemExit("Corpus absent : lancer python -m src.legal_retrieval.corpus.ingest_sections")
    report = evaluate(load_golden(), store)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # Windows console
    for r in report["rows"]:
        rank = r["rank"] if r["rank"] else "-"
        print(f"{r['id']:<4} {r['kind']:<15} {r['status']:<6} rang={rank!s:<3} "
              f"raw={r['raw_top']:<7} cov={r['coverage']:<5} cos={r['cosine']!s:<6} n°={'oui' if r['article_number_asked'] else 'non'}  top1={r['top1']}")
    s = report["summary"]
    print(f"\nquestions mesurées : {s['n_questions']}  (ignorées, a_completer : "
          f"{len(report['skipped_a_completer'])})")
    c = s["core"]
    # R@3 est en tête de rapport parce que l'agent consommateur ne lit que les
    # premiers articles : une bonne source classée 7e est une source qu'il ne voit pas.
    print(f"sujet+numero (n={c['n']}) : R@1 {_pct(c['recall@1'])}  R@3 {_pct(c['recall@3'])}  "
          f"R@5 {_pct(c['recall@5'])}  "
          f"R@10 {_pct(c['recall@10'])}  (cible 88 %)  MRR {c['mrr'] if c['mrr'] is None else round(c['mrr'], 3)}")
    m = s["multi_source"]
    # Couverture : part des sources attendues réellement rendues. Le rappel, lui, se
    # contente d'une seule ; l'écart entre les deux lignes mesure ce qui reste à faire
    # sur la recherche multi-textes.
    print(f"couverture (n={c['n']}) : C@1 {_pct(c['coverage@1'])}  "
          f"C@3 {_pct(c['coverage@3'])}  C@10 {_pct(c['coverage@10'])}")
    print(f"dont multi-sources (n={m['n']}) : C@10 {_pct(m['coverage@10'])}  "
          f"contre R@10 {_pct(m['recall@10'])}  -> {m['ids']}")
    print("R@10 par type :", {k: _pct(v) for k, v in s["per_kind_recall@10"].items()})
    print(f"abstention hors périmètre : {_pct(s['abstention'])}  (cible 85 %)")
    ta = s["temporal_accuracy"]
    if ta["n"] == 0:
        print(f"précision temporelle : n=0 ({ta['note']})")
    else:
        print(f"précision temporelle (n={ta['n']}) : {_pct(ta['accuracy'])}  (cible 90 %)")
    print("refus à tort :", s["false_refusals"], " | ratées à 10 :", s["missed@10"])
    print("recherche :", s["retrieval"])
    rr = s["rerank"]
    lat = s["latency"]
    print(f"rerank : {rr['mode']}" + ("" if rr["mode"] == "off" else
          f"  ({rr['model']}@{rr['revision'][:8]}, N={rr['n']}, max_w={rr['max_windows']}"
          + (f", min={rr['min']}" if rr["mode"] == "porte" else "") + ")")
          + f"  {rr['seconds_per_question']} s/question")
    print(f"latence : mean={lat['latency_mean_s']} s  P50={lat['latency_p50_s']} s  "
          f"P95={lat['latency_p95_s']} s  cold_start={lat['cold_start_s']} s")
    for title, key in (("seuil brut", "threshold_study"), ("seuil couverture", "coverage_study"),
                       ("seuil cosinus", "cosine_study")):
        if key not in s:
            continue
        print(f"\n{title:<16} R@10     abstention  questions du périmètre refusées")
        for t in s[key]:
            print(f"{t['threshold']:<16} {_pct(t['recall@10'])}  {_pct(t['abstention'])}    "
                  f"{t['core_refused']}")
    if "rerank_study" in s:  # porte: the same table on the rerank probability
        print(f"\n{'seuil rerank':<16} R@10     abstention  questions du périmètre refusées")
        for t in s["rerank_study"]:
            print(f"{t['threshold']:<16} {_pct(t['recall@10'])}  {_pct(t['abstention'])}    "
                  f"{t['in_scope_refused']}")
    if not args.no_save:
        RESULTS.mkdir(exist_ok=True)
        out = RESULTS / results_name(report["date"], s)  # suffixed with rerank: no overwrite
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"\n-> {out}")
    if baseline_data is not None and baseline_path is not None:
        reg = compare_to_baseline(report, baseline_data, baseline_path)
        print("\n" + format_regression_table(reg))
        if reg.failed:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
