"""Tests for the DS2 contract CLI (`src/legal_retrieval/contract/cli.py`)."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from src.legal_retrieval.contract import cli
from src.legal_retrieval.contract.handler import CONTRACT_VERSION
from src.legal_retrieval.corpus.ingest_sections import run


def _section(article: str, text: str) -> dict[str, Any]:
    heading = f"الفصل {article}"
    return {
        "source_article": article,
        "source_heading": heading,
        "title": heading,
        "content_type": None,
        "content": text,
        "paragraphs": [text],
    }


@pytest.fixture
def synthetic_corpus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir()
    digest = {
        "sections": [
            _section("1", "يتمتع العامل بعطلة سنوية خالصة الأجر."),
            _section("2", "تصرف منحة النقل شهريا لكل عامل."),
        ]
    }
    (raw / "الاتفاقية المشتركة القطاعية للبناء والأشغال العامة.json").write_text(
        json.dumps(digest, ensure_ascii=False), encoding="utf-8"
    )
    out = tmp_path / "corpus"
    run(raw, out)
    monkeypatch.setenv("DS2_CORPUS_DIR", str(out))
    return out


def test_cli_demo_mode_prints_valid_json(
    synthetic_corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["--demo"])
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["contract_version"] == CONTRACT_VERSION
    assert payload["status"] in {"ok", "refus"}


def test_cli_reads_request_file_and_preserves_arabic(
    synthetic_corpus: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    req_file = tmp_path / "req.json"
    req_file.write_text(
        json.dumps(
            {
                "contract_version": CONTRACT_VERSION,
                "request_id": "cli-file-1",
                "query": "الفصل 1",
                "sector": "btp",
                "top_k": 5,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    cli.main([str(req_file)])
    out = capsys.readouterr().out
    assert "عطلة" in out  # Arabic kept unescaped (ensure_ascii=False)
    payload = json.loads(out)
    assert payload["status"] == "ok"
    assert payload["request_id"] == "cli-file-1"
    assert payload["results"][0]["version_group"] == "CCS-BTP-ART-1"


def test_cli_reads_request_from_stdin(
    synthetic_corpus: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    request = {
        "contract_version": CONTRACT_VERSION,
        "request_id": "cli-stdin-1",
        "query": "منحة النقل",
        "sector": "btp",
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(request, ensure_ascii=False)))
    cli.main([])
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    assert payload["request_id"] == "cli-stdin-1"
    assert any(r["version_group"] == "CCS-BTP-ART-2" for r in payload["results"])
