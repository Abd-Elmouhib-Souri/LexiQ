"""D21 v0.2: every published sector alias names exactly one sector; every shared term asks for a precision.

Checked with contract.vocabulary.resolve_sector (normalize_arabic; Latin terms as whole
words, Arabic terms as substrings; labels and aliases name a sector; with no sector
named, the first sector_ambiguities rule found gives the choices DS1 must offer).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.legal_retrieval.contract.vocabulary import (
    SectorResolution,
    load_vocabulary,
    resolve_sector,
)
from src.legal_retrieval.corpus.normalize import normalize_arabic

_D30 = Path(__file__).resolve().parents[2] / "shared" / "sectors" / "sectors.v0.json"

_ALIASES = [(s["code"], a) for s in load_vocabulary()["sectors"] for a in s["aliases"]]
_AMBIGUOUS = [(tuple(r["codes"]), t.strip()) for r in load_vocabulary()["sector_ambiguities"]
              for t in r["alias"].split("/") if t.strip()]


@pytest.mark.parametrize(("code", "alias"), _ALIASES, ids=[f"{c}:{a}" for c, a in _ALIASES])
def test_published_alias_names_exactly_one_sector(code: str, alias: str) -> None:
    assert resolve_sector(alias) == SectorResolution(code)


@pytest.mark.parametrize(("codes", "term"), _AMBIGUOUS, ids=[t for _, t in _AMBIGUOUS])
def test_shared_term_asks_for_a_precision(codes: tuple[str, ...], term: str) -> None:
    """A bare shared term names no sector, and its own rule gives the choices."""
    assert resolve_sector(term) == SectorResolution(None, codes)


def test_labels_still_name_their_own_sector() -> None:
    for s in load_vocabulary()["sectors"]:
        for label in (s["label_fr"], s["label_ar"]):
            assert resolve_sector(label) == SectorResolution(s["code"]), label


def test_shared_terms_are_never_published_aliases() -> None:
    aliases = {normalize_arabic(a) for _, a in _ALIASES}
    assert not aliases & {normalize_arabic(t) for _, t in _AMBIGUOUS}


def test_construction_materials_cases() -> None:
    assert resolve_sector("commerce de matériaux de construction") == SectorResolution("commerce_materiaux_bois_acier")
    assert resolve_sector("fabrication de matériaux de construction") == SectorResolution("materiaux_construction")
    assert resolve_sector("تجارة مواد البناء") == SectorResolution("commerce_materiaux_bois_acier")
    assert resolve_sector("صناعة مواد البناء") == SectorResolution("materiaux_construction")
    both = ("commerce_materiaux_bois_acier", "materiaux_construction")
    for term in ("matériaux de construction", "مواد البناء"):
        assert resolve_sector(term) == SectorResolution(None, both)
    # The specific rule comes before « البناء / construction / bâtiment ».
    assert resolve_sector("bâtiment") == SectorResolution(None, ("btp", "construction_metallique"))


def test_d30_carries_the_same_aliases_and_ambiguities() -> None:
    table = json.loads(_D30.read_text(encoding="utf-8"))
    assert {s["ds2_code"]: s["aliases"] for s in table["sectors"]} == {
        s["code"]: s["aliases"] for s in load_vocabulary()["sectors"]}
    assert table["sector_ambiguities"] == load_vocabulary()["sector_ambiguities"]
