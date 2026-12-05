"""Vocabulary of the legal_retrieval.v0 request fields (D21), for DS1.

    from src.legal_retrieval.contract.vocabulary import sector_codes, worker_category_codes
    from src.legal_retrieval.contract.vocabulary import resolve_sector

The JSON file (data/mock_cards/legal_retrieval_vocabulary.v0.json) is the
reference; these helpers only read it, so DS1 never copies the lists by hand.
resolve_sector() applies the D21 rule to a question: one sector named -> its code;
several sectors named, or only an ambiguous word ("métallurgie") -> no code and the
choices DS1 must offer in its clarification question; nothing -> sector = null.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from ..corpus.normalize import normalize_arabic

# vocabulary.py -> contract -> legal_retrieval -> src -> <repo root>
VOCABULARY_PATH = (Path(__file__).resolve().parents[3]
                   / "data" / "mock_cards" / "legal_retrieval_vocabulary.v0.json")


@cache
def load_vocabulary() -> dict[str, Any]:
    """The whole vocabulary file (read once)."""
    data: dict[str, Any] = json.loads(VOCABULARY_PATH.read_text(encoding="utf-8"))
    return data


def sector_codes() -> list[str]:
    """Values DS1 may send in `sector` (null = no sector given)."""
    return [s["code"] for s in load_vocabulary()["sectors"]]


def worker_category_codes() -> list[str]:
    """Values DS1 may send in `worker_category` (null = not given)."""
    return [c["code"] for c in load_vocabulary()["worker_categories"]]


@dataclass(frozen=True)
class SectorResolution:
    """What a question says about the sector, under the D21 rule.

    code    : the one sector named explicitly (send it as `sector`), else None;
    clarify : when code is None, the sector codes DS1 must offer in its question
              (empty = nothing about a sector: send sector = null, no question).
    """

    code: str | None
    clarify: tuple[str, ...] = ()


def _is_arabic(term: str) -> bool:
    return any(0x0600 <= ord(ch) <= 0x06FF for ch in term)  # Arabic Unicode block


def _names(text: str, term: str) -> bool:
    """Whether `term` occurs in `text` (both already normalized).

    Latin terms are whole words ("fonderies" does not make "fonderie" match a
    longer word); Arabic terms are substrings, so a conjunction written together
    with the noun ("والمسابك") does not hide it. "للمسابك" drops the alef of
    "المسابك" and is not found by that alias (same reason the registry keywords
    are written without "ال").
    """
    if not term:
        return False
    if _is_arabic(term):
        return term in text
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text) is not None


def _ambiguity_terms(entry: dict[str, Any]) -> list[str]:
    """ "métallurgie / metallurgie / المعادن" -> its words, normalized."""
    return [normalize_arabic(t) for t in entry["alias"].split("/") if t.strip()]


def resolve_sector(question: str) -> SectorResolution:
    """Apply D21 to a question: explicit sector first, then the documented ambiguities."""
    text = normalize_arabic(question)
    data = load_vocabulary()
    named = [s["code"] for s in data["sectors"]
             if any(_names(text, normalize_arabic(t))
                    for t in (s["label_fr"], s["label_ar"], *s["aliases"]))]
    if len(named) == 1:  # one sector named explicitly: it wins over any ambiguous word
        return SectorResolution(named[0])
    if named:  # several sectors named in the same question: DS1 asks which one
        return SectorResolution(None, tuple(named))
    for entry in data["sector_ambiguities"]:  # only an ambiguous word: DS1 asks between its codes
        if any(_names(text, t) for t in _ambiguity_terms(entry)):
            return SectorResolution(None, tuple(entry["codes"]))
    return SectorResolution(None)  # no sector in the question: sector = null
