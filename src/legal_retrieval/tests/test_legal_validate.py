"""Tests of evaluation/validate.py: calibration / test split of the rerank gate threshold.

Synthetic rows only (no model, no corpus): the module reads stored results.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.legal_retrieval.evaluation import metrics, validate


def _row(rid: str, kind: str, top: float | None, rank: int | None = None,
         number: bool = False, **extra: Any) -> dict[str, Any]:
    """A stored row of a porte run (only the fields validate.py reads)."""
    return {"id": rid, "kind": kind, "status": "ok", "rerank_top": top, "rank_ungated": rank,
            "article_number_asked": number, "expected": [f"{rid}-ART"], **extra}


def _separated(n_core: int = 20, n_out: int = 20) -> list[dict[str, Any]]:
    """Clear gap: found core questions at 0.80-0.99, out-of-scope at 0.001-0.009."""
    core = [_row(f"G{i:02}", "sujet", 0.80 + i * 0.009, rank=1) for i in range(n_core)]
    out = [_row(f"H{i:02}", "hors_perimetre", 0.001 + i * 0.0004) for i in range(n_out)]
    return core + out


# --- split -------------------------------------------------------------------------------

def test_split_is_deterministic_and_replayable() -> None:
    rows = _separated()
    first = validate.split(rows, seed=7)
    again = validate.split(list(reversed(rows)), seed=7)  # input order does not matter
    assert [r["id"] for r in first[0]] == [r["id"] for r in again[0]]
    assert [r["id"] for r in first[1]] == [r["id"] for r in again[1]]
    other = validate.split(rows, seed=8)
    assert {r["id"] for r in other[0]} != {r["id"] for r in first[0]}  # another seed, another draw


def test_split_is_stratified_by_kind_and_complete() -> None:
    rows = _separated(n_core=13, n_out=9) + [_row("N1", "numero", None, rank=1, number=True)]
    calibration, test = validate.split(rows, seed=3)
    ids = [r["id"] for r in calibration + test]
    assert sorted(ids) == sorted(r["id"] for r in rows) and len(set(ids)) == len(ids)  # partition
    for kind, total in (("sujet", 13), ("hors_perimetre", 9), ("numero", 1)):
        in_calib = sum(r["kind"] == kind for r in calibration)
        assert in_calib == -(-total // 2)  # half per kind, the odd one in calibration


def test_explicit_split_field_wins_and_must_be_complete() -> None:
    rows = [_row("G1", "sujet", 0.9, 1, split="test"), _row("H1", "hors_perimetre", 0.01,
                                                           split="calibration")]
    calibration, test = validate.split(rows, seed=0)
    assert [r["id"] for r in calibration] == ["H1"] and [r["id"] for r in test] == ["G1"]
    with pytest.raises(ValueError, match="split"):  # half explicit: ambiguous, refused
        validate.split(rows + [_row("G2", "sujet", 0.9, 1)], seed=0)
    with pytest.raises(ValueError, match="split"):
        validate.split([_row("G1", "sujet", 0.9, 1, split="dev")], seed=0)


# --- choice: calibration only -------------------------------------------------------------

def test_choice_never_reads_the_test_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = _separated()
    seen: list[set[str]] = []
    real = validate.choose_threshold

    def spy(calibration: list[dict[str, Any]]) -> validate.Choice:
        seen.append({r["id"] for r in calibration})
        return real(calibration)

    monkeypatch.setattr(validate, "choose_threshold", spy)
    run = validate.validate_seed(rows, seed=5)
    assert seen == [set(run["calibration"])]  # called once, with the calibration rows only
    assert not seen[0] & set(run["test"])
    # changing the TEST rows (even absurdly) never moves the threshold chosen
    test_ids = set(run["test"])
    poisoned = [dict(r, rerank_top=0.5) if r["id"] in test_ids else r for r in rows]
    assert validate.validate_seed(poisoned, seed=5)["choice"] == run["choice"]


def test_clear_separation_gives_full_abstention_and_keeps_recall() -> None:
    report = validate.validate(_separated(), seeds=10)
    assert report["no_threshold"] == []
    for run in report["runs"]:
        c, o = run["choice"], run["outcome"]
        assert c.low < c.threshold <= c.high  # inside the plateau
        assert c.threshold == pytest.approx((c.low * c.high) ** 0.5)  # its geometric middle
        assert o.abstention == 1.0 and o.recall10 == 1.0  # every out refused, no core lost
    assert report["abstention_test"] == {"min": 1.0, "median": 1.0, "max": 1.0}


def test_known_threshold_on_a_hand_made_calibration() -> None:
    calibration = [_row("G1", "sujet", 0.09, rank=2),  # lowest protected core value
                   _row("G2", "sujet", 0.95, rank=1),
                   _row("G3", "sujet", 0.01, rank=None),  # not found: does not limit the plateau
                   _row("H1", "hors_perimetre", 0.0004),
                   _row("H2", "hors_perimetre", 0.0099),
                   _row("H3", "hors_perimetre", 0.30)]  # above G1: cannot be refused safely
    choice = validate.choose_threshold(calibration)
    assert choice.low == pytest.approx(0.0099) and choice.high == 0.09
    assert choice.threshold == pytest.approx((0.0099 * 0.09) ** 0.5)  # ~0.0298


def test_overlap_without_any_safe_threshold_is_reported() -> None:
    calibration = [_row("G1", "sujet", 0.05, rank=1), _row("H1", "hors_perimetre", 0.2)]
    choice = validate.choose_threshold(calibration)
    assert choice.threshold is None and "chevauchent" in choice.reason
    rows = [dict(r, split="calibration") for r in calibration] + [
        _row("G9", "sujet", 0.9, rank=1, split="test")]
    assert validate.validate(rows, seeds=1)["no_threshold"] == [0]


def test_refusal_rule_is_the_one_of_the_porte_gate() -> None:
    rows = [_row("N1", "numero", None, rank=1, number=True),  # number asked: always answers
            _row("F1", "francais", None),  # no candidate: refused
            _row("G1", "sujet", 0.02, rank=1), _row("G2", "sujet", 0.04, rank=1),
            _row("H1", "hors_perimetre", 0.001)]
    assert [r["id"] for r in rows if validate.refused(r, 0.03)] == ["F1", "G1", "H1"]
    # same rule as metrics.rerank_study (the measure of a porte run)
    study = {t["threshold"]: t for t in metrics.rerank_study(rows)}
    assert study[0.03]["in_scope_refused"] == ["F1", "G1"]


# --- guard and command line ----------------------------------------------------------------

def test_small_number_of_out_of_scope_questions_raises_a_warning() -> None:
    assert "8 questions hors périmètre" in validate.validate(_separated(n_out=8), 2)["warning"]
    assert validate.validate(_separated(n_out=30), 2)["warning"] is None  # 30: enough


def test_command_line_reads_a_porte_file_and_refuses_another(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    porte = tmp_path / "porte.json"
    porte.write_text(json.dumps({"summary": {"rerank": {"mode": "porte"}},
                                 "rows": _separated(n_out=8)}), encoding="utf-8")
    validate.main([str(porte), "--seeds", "3"])
    out = capsys.readouterr().out
    assert out.startswith("AVERTISSEMENT : 8 questions hors périmètre")  # first line
    assert "R@10 cœur test" in out
    ordre = tmp_path / "ordre.json"
    ordre.write_text(json.dumps({"summary": {"rerank": {"mode": "ordre"}}, "rows": []}),
                     encoding="utf-8")
    with pytest.raises(ValueError, match="porte"):  # no rank_ungated in an ordre run
        validate.main([str(ordre)])
