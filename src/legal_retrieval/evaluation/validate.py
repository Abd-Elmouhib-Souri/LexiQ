"""Validation of the rerank gate threshold (DS2_RERANK_MIN) by a calibration / test split.

    python -m src.legal_retrieval.evaluation.validate <results-porte.json> [--seeds 20]

READ-ONLY: works on a results file written by `metrics --rerank porte` (its rows carry
rerank_top and rank_ungated). The model is never run again and the corpus is not read.

- Split: stratified by kind, deterministic for a seed (same seed -> same split). An
  explicit "split" field on the rows ("calibration" / "test") wins; otherwise 50 / 50.
- Choice, on the CALIBRATION rows only: refusal rule of bm25._ranked_porte (no article
  number asked AND rerank_top missing or < t). Candidates = rerank_top of the calibration
  out-of-scope questions + EPS. Plateau = thresholds that refuse no found core question
  (rank_ungated <= 10 kept) while refusing as many out-of-scope ones as possible; the
  chosen threshold is its geometric middle (log scale). No such threshold -> said so.
- Measure, on the TEST rows, once, at the frozen threshold: abstention (out-of-scope test
  questions refused) and core Recall@10 (core test questions found and not refused).
  The test rows are never passed to the choice.
- Robustness: the same over N seeds -> min / median / max of threshold, abstention, R@10.
- Guard: fewer than MIN_OUT_OF_SCOPE out-of-scope questions -> warning first (indicative).
Only ids and scores are printed: no article text (NDA).
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .metrics import CORE_KINDS, OUT_OF_SCOPE

MIN_OUT_OF_SCOPE = 30  # below: too few out-of-scope questions to trust a threshold
EPS = 1e-4  # candidate just above an out-of-scope value (rerank_top is stored to 4 decimals)
FLOOR = 1e-6  # lower bound of the plateau for the log-scale middle (a stored value can be 0.0)
SPLITS = ("calibration", "test")
REQUIRED = ("id", "kind", "status", "rerank_top", "rank_ungated", "article_number_asked",
            "expected")


@dataclass
class Choice:
    """Threshold chosen on the calibration rows (threshold None = no threshold holds)."""

    threshold: float | None
    low: float | None  # highest refused out-of-scope value (plateau = ]low, high])
    high: float | None  # lowest protected core value (refusing above it loses recall)
    reason: str = ""


@dataclass
class Outcome:
    """Measure of one frozen threshold on the test rows."""

    abstention: float | None
    recall10: float | None
    n_out: int
    n_core: int
    refused_out: list[str] = field(default_factory=list)
    in_scope_refused: list[str] = field(default_factory=list)


def load_rows(path: Path) -> list[dict[str, Any]]:
    """Rows of a "porte" results file; any other file is refused (no rank_ungated in it)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    mode = (data.get("summary", {}).get("rerank") or {}).get("mode")
    if mode != "porte":
        raise ValueError(f"{path.name} : mesure en mode {mode!r}, un run --rerank porte est attendu")
    rows: list[dict[str, Any]] = data["rows"]
    for row in rows:
        missing = [k for k in REQUIRED if k not in row]
        if missing:
            raise ValueError(f"{row.get('id', '?')} : champs absents {missing}")
    return rows


def refused(row: dict[str, Any], threshold: float) -> bool:
    """Refusal rule of bm25._ranked_porte, replayed on a stored row."""
    if row["article_number_asked"]:
        return False  # an article number asked always answers
    return row["rerank_top"] is None or row["rerank_top"] < threshold  # no candidate, or too weak


def found(row: dict[str, Any]) -> bool:
    """Expected article in the first 10 when the gate lets the question through."""
    return row["rank_ungated"] is not None and row["rank_ungated"] <= 10


def is_core(row: dict[str, Any]) -> bool:
    return row["kind"] in CORE_KINDS


def is_out(row: dict[str, Any]) -> bool:
    return row["kind"] == OUT_OF_SCOPE


def split(rows: list[dict[str, Any]], seed: int,
          share: float = 0.5) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(calibration, test). Explicit "split" field first; else stratified by kind, by seed."""
    marked = [r for r in rows if "split" in r]
    if marked:  # explicit split: all rows or none, never half decided
        if len(marked) != len(rows) or any(r["split"] not in SPLITS for r in rows):
            raise ValueError(f'champ "split" partiel ou invalide (valeurs : {", ".join(SPLITS)})')
        return ([r for r in rows if r["split"] == "calibration"],
                [r for r in rows if r["split"] == "test"])
    rng = random.Random(seed)  # one generator per seed: the whole split replays exactly
    calibration: list[dict[str, Any]] = []
    test: list[dict[str, Any]] = []
    for kind in sorted({r["kind"] for r in rows}):  # fixed order of kinds
        group = sorted((r for r in rows if r["kind"] == kind), key=lambda r: r["id"])
        rng.shuffle(group)
        cut = math.ceil(len(group) * share)  # odd count: the extra one goes to calibration
        calibration += group[:cut]
        test += group[cut:]
    return calibration, test


def choose_threshold(calibration: list[dict[str, Any]]) -> Choice:
    """Middle (log scale) of the plateau, computed on the calibration rows ONLY."""
    # core questions found without an article number: refusing one of them loses recall,
    # which happens as soon as threshold > its rerank_top -> the plateau stops at the lowest
    protected = [r["rerank_top"] for r in calibration
                 if is_core(r) and not r["article_number_asked"] and found(r)
                 and r["rerank_top"] is not None]
    high = min(protected) if protected else 1.0  # nothing to protect: up to 1
    candidates = sorted({r["rerank_top"] + EPS for r in calibration
                         if is_out(r) and r["rerank_top"] is not None})
    if not candidates:
        return Choice(None, None, high, "aucun hors-périmètre noté en calibration")
    safe = [t for t in candidates if t <= high]  # each one refuses no protected question
    if not safe:
        return Choice(None, None, high, "aucun seuil ne refuse un hors-périmètre sans refuser "
                      "une question du cœur trouvée (scores qui se chevauchent)")
    low = max(safe) - EPS  # the highest out-of-scope value still refused
    # every t in ]low, high] gives the same calibration result: take its geometric middle
    return Choice(math.sqrt(max(low, FLOOR) * high), low, high)


def measure(test: list[dict[str, Any]], threshold: float) -> Outcome:
    """Abstention and core Recall@10 of a FROZEN threshold on the test rows."""
    outside = [r for r in test if is_out(r)]
    core = [r for r in test if is_core(r)]
    kept = [r for r in core if not refused(r, threshold) and found(r)]
    return Outcome(
        abstention=(sum(refused(r, threshold) for r in outside) / len(outside)) if outside else None,
        recall10=(len(kept) / len(core)) if core else None,
        n_out=len(outside), n_core=len(core),
        refused_out=[r["id"] for r in outside if refused(r, threshold)],
        in_scope_refused=[r["id"] for r in test if not is_out(r) and refused(r, threshold)])


def validate_seed(rows: list[dict[str, Any]], seed: int) -> dict[str, Any]:
    """One split: choice on calibration, then ONE measure on test."""
    calibration, test = split(rows, seed)
    choice = choose_threshold(calibration)  # the test rows are not passed here
    outcome = measure(test, choice.threshold) if choice.threshold is not None else None
    return {"seed": seed, "choice": choice, "outcome": outcome,
            "calibration": [r["id"] for r in calibration], "test": [r["id"] for r in test]}


def _spread(values: list[float]) -> dict[str, float] | None:
    return ({"min": min(values), "median": statistics.median(values), "max": max(values)}
            if values else None)


def validate(rows: list[dict[str, Any]], seeds: int = 20) -> dict[str, Any]:
    """validate_seed for seeds 0..N-1, plus the spread of what they give."""
    runs = [validate_seed(rows, s) for s in range(seeds)]
    ok = [r for r in runs if r["outcome"] is not None]
    n_out = sum(1 for r in rows if is_out(r))
    return {
        "n_out_of_scope": n_out,
        "warning": (f"AVERTISSEMENT : {n_out} questions hors périmètre seulement (< {MIN_OUT_OF_SCOPE}) : "
                    "seuil et mesures INDICATIFS, à refaire sur un golden élargi."
                    if n_out < MIN_OUT_OF_SCOPE else None),
        "runs": runs,
        "no_threshold": [r["seed"] for r in runs if r["outcome"] is None],
        "threshold": _spread([r["choice"].threshold for r in ok]),
        "abstention_test": _spread([r["outcome"].abstention for r in ok
                                    if r["outcome"].abstention is not None]),
        "recall10_test": _spread([r["outcome"].recall10 for r in ok
                                  if r["outcome"].recall10 is not None]),
    }


def _pct(x: float | None) -> str:
    return "  -  " if x is None else f"{100 * x:5.1f} %"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="DS2 : validation du seuil rerank (calibration / test)")
    parser.add_argument("results", type=Path, help="fichier de résultats d'un run --rerank porte")
    parser.add_argument("--seeds", type=int, default=20, help="nombre de tirages (défaut 20)")
    args = parser.parse_args(argv)
    if args.seeds < 1:
        raise SystemExit("--seeds doit être >= 1")
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # Windows console
    rows = load_rows(args.results)
    report = validate(rows, args.seeds)
    if report["warning"]:  # first line: impossible to miss
        print(report["warning"])
    print(f"fichier : {args.results.name}  ({len(rows)} questions, "
          f"{report['n_out_of_scope']} hors périmètre)  tirages : {args.seeds}")
    print("\nseed  seuil choisi  plateau ]bas, haut]        abstention test  R@10 cœur test  "
          "hors-pér. refusés (test)  in-scope refusés (test)")
    for run in report["runs"]:
        c, o = run["choice"], run["outcome"]
        if o is None:
            print(f"{run['seed']:<5} aucun         -                          {c.reason}")
            continue
        plateau = f"]{c.low:.4f}, {c.high:.4f}]"
        print(f"{run['seed']:<5} {c.threshold:<13.4f} {plateau:<26} "
              f"{_pct(o.abstention)} ({len(o.refused_out)}/{o.n_out})  "
              f"{_pct(o.recall10)} (n={o.n_core})   {o.refused_out}  {o.in_scope_refused}")
    print(f"\ntirages sans seuil tenable : {len(report['no_threshold'])} {report['no_threshold']}")
    for title, key, fmt in (("seuil", "threshold", lambda v: f"{v:.4f}"),
                            ("abstention test", "abstention_test", _pct),
                            ("R@10 cœur test", "recall10_test", _pct)):
        spread = report[key]
        print(f"{title:<16} " + ("  -" if spread is None else
                                  "  ".join(f"{k} {fmt(spread[k])}" for k in ("min", "median", "max"))))


if __name__ == "__main__":
    main()
