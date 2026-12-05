"""Tests du générateur déterministe de l'expérience (sans Paddle).

Ignorés si numpy, cv2 (opencv) ou pymupdf ne sont pas installés : `data_gen.py` en a besoin pour le rendu.
"""

from __future__ import annotations

import pytest

pytest.importorskip("numpy")
pytest.importorskip("cv2")
pytest.importorskip("pymupdf")

import data_gen
import numpy as np


def test_make_texts_is_deterministic_and_filters_unknown_chars() -> None:
    charset = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .:/-'éèàâôûçÉ")
    charset |= {chr(c) for c in range(0x0600, 0x0700)}
    sizes = {"train": 20, "val": 5, "test": 5, "generic": 4}
    a, rej_a = data_gen.make_texts(7, sizes, charset, ["arial.ttf"])
    b, rej_b = data_gen.make_texts(7, sizes, charset, ["arial.ttf"])
    assert a == b and rej_a == rej_b
    assert all(set(s.text) <= charset for s in a)
    assert [s.split for s in a].count("train") == 20
    tiny, rejected = data_gen.make_texts(7, {"train": 3}, charset - {"e"}, ["arial.ttf"])
    assert len(tiny) == 3 and all("e" not in s.text for s in tiny) and rejected >= 0


@pytest.mark.skipif(not (data_gen.FONT_DIR / "arial.ttf").exists(), reason="polices Windows absentes")
def test_rendering_is_deterministic() -> None:
    sample = data_gen.Sample("test", 3, "الأجر الأساسي 424.100", "arial.ttf")
    one, two = data_gen.render_sample(sample, 42), data_gen.render_sample(sample, 42)
    assert one.dtype == np.uint8 and one.ndim == 2 and one.shape[1] > one.shape[0]
    assert np.array_equal(one, two)
    other = data_gen.render_sample(data_gen.Sample("test", 4, sample.text, "arial.ttf"), 42)
    assert not np.array_equal(one, other) or one.shape != other.shape
