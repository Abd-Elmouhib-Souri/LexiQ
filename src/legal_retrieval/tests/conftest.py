"""Pytest setup for DS2: make `src.legal_retrieval` importable and isolate unit tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# tests -> legal_retrieval -> src -> <repo root>
REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture(autouse=True)
def _isolate_unit_tests_from_local_model_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep unit and synthetic-corpus tests fast and independent of local ONNX/dense caches.

    Production defaults (DS2_RERANK=porte, DS2_DENSE_LOCAL=on) have no silent fallback;
    tests covering those defaults or local models explicitly delete or override these vars.
    """
    monkeypatch.setenv("DS2_RERANK", "off")
    monkeypatch.setenv("DS2_DENSE_LOCAL", "off")
