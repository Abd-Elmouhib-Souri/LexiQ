"""D21 tests: the vocabulary sent to DS1 stays valid and consistent with the code."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from src.legal_retrieval.contract.handler import _demo, handle
from src.legal_retrieval.contract.vocabulary import (
    VOCABULARY_PATH,
    SectorResolution,
    load_vocabulary,
    resolve_sector,
    sector_codes,
    worker_category_codes,
)
from src.legal_retrieval.corpus.registry import REGISTRY

_SCHEMA = VOCABULARY_PATH.parent / "schemas" / "legal_retrieval_vocabulary.v0.schema.json"
_D30 = VOCABULARY_PATH.parents[2] / "src" / "shared" / "sectors" / "sectors.v0.json"
_ARCHIVE = VOCABULARY_PATH.parents[2] / "src" / "legal_retrieval" / "corpus" / "archive_sources.v0.json"
CM = "construction_metallique"
FONDERIES = "fonderies_metallurgie_constructions_mecaniques"


def test_vocabulary_matches_its_schema() -> None:
    schema = json.loads(Path(_SCHEMA).read_text(encoding="utf-8"))
    assert list(Draft202012Validator(schema).iter_errors(load_vocabulary())) == []


def test_sectors_are_exactly_the_archive_sectoral_sources() -> None:
    """The vocabulary publishes the 54 sectoral conventions of the D120 source table (and only them)."""
    archive = json.loads(_ARCHIVE.read_text(encoding="utf-8"))["sources"]
    expected = {e["ds2_code"]: e["source_id"] for e in archive if e["type"] == "sectoral_convention"}
    vocabulary = {s["code"]: s["source_id"] for s in load_vocabulary()["sectors"]}
    assert vocabulary == expected and len(vocabulary) == 54


def test_registry_sectors_are_vocabulary_sectors() -> None:
    """The legacy registry (9 files) uses the same sector codes as the vocabulary."""
    vocabulary = {s["code"]: s["source_id"] for s in load_vocabulary()["sectors"]}
    for entry in REGISTRY:
        if entry.sector is not None:
            assert vocabulary[entry.sector] == entry.source_id


def test_all_sectors_sources_are_the_registry_sources_without_sector() -> None:
    expected = {e.source_id for e in REGISTRY if e.sector is None}
    assert {s["source_id"] for s in load_vocabulary()["all_sectors_sources"]} == expected


def test_codes_are_unique() -> None:
    for codes in (sector_codes(), worker_category_codes()):
        assert len(codes) == len(set(codes))


def test_category_sectors_are_known_sector_codes() -> None:
    known = set(sector_codes())
    for category in load_vocabulary()["worker_categories"]:
        assert set(category.get("sectors", [])) <= known, category["code"]


def test_mock_and_examples_only_use_vocabulary_codes() -> None:
    assert {r["sector"] for r in _demo()["response"]["results"]} <= {*sector_codes(), None}
    for code in [*sector_codes(), *worker_category_codes()]:  # accepted by the contract
        field = "sector" if code in sector_codes() else "worker_category"
        response = handle({**_demo()["request"], field: code})
        assert response["status"] in ("ok", "refus")
        assert not response["refus"] or response["refus"]["code"] != "PARAM_INVALIDE"


def test_ambiguous_words_are_never_plain_aliases() -> None:
    """D21 v0.1: "bâtiment" and "métallurgie" make DS1 ask, they never pick a sector."""
    data = load_vocabulary()
    aliases = {a.lower() for s in data["sectors"] for a in s["aliases"]}
    assert "bâtiment" not in aliases and "métallurgie" not in aliases
    ambiguous = " ".join(a["alias"] for a in data["sector_ambiguities"])
    assert "bâtiment" in ambiguous and "métallurgie" in ambiguous


# --- D21 v0.2: fonderies-métallurgie published, "métallurgie" alone asks between two ---------

def test_fonderies_sector_is_copied_from_the_archive_table() -> None:
    """Code, source and labels come from archive_sources.v0.json (D120), never retyped."""
    archive = {e["source_id"]: e for e in json.loads(_ARCHIVE.read_text(encoding="utf-8"))["sources"]}
    sector = next(s for s in load_vocabulary()["sectors"] if s["code"] == FONDERIES)
    entry = archive[sector["source_id"]]
    assert (sector["code"], sector["label_fr"], sector["label_ar"]) == (
        entry["ds2_code"], entry["label_fr"], entry["label_ar"])


@pytest.mark.parametrize("question", [
    "Quel est le salaire minimum en construction métallique ?",
    "Prime de panier pour la charpente métallique",
    "ما هي منحة النقل في البناء المعدني",
])
def test_construction_metallique_routes_to_its_sector(question: str) -> None:
    assert resolve_sector(question) == SectorResolution(CM)


@pytest.mark.parametrize("question", [
    "Ancienneté d'un ouvrier de fonderie",
    "congés dans les fonderies",
    "grille des constructions mécaniques",
    "ما هي العطلة السنوية في المسابك",
    "منحة الإنتاج في الحدادة والمسابك",  # "و" written together: Arabic matched as a substring
    "الاتفاقية المشتركة القطاعية للمسابك والتعدين والبناءات الميكانيكية",
])
def test_fonderies_metallurgie_routes_to_its_sector(question: str) -> None:
    assert resolve_sector(question) == SectorResolution(FONDERIES)


@pytest.mark.parametrize("question", [
    "Quel préavis dans la métallurgie ?",
    "salaire metallurgie",  # without accent
    "منحة الإنتاج في قطاع المعادن",
    "قطاع التعدين",
])
def test_metallurgie_alone_asks_between_the_two_conventions(question: str) -> None:
    """No automatic choice: DS1 asks construction métallique or fonderies-métallurgie."""
    assert resolve_sector(question) == SectorResolution(None, (CM, FONDERIES))


@pytest.mark.parametrize("question,code", [
    ("métallurgie : je travaille en construction métallique", CM),
    ("fonderie de la métallurgie", FONDERIES),
])
def test_an_explicit_sector_wins_over_the_ambiguous_word(question: str, code: str) -> None:
    assert resolve_sector(question) == SectorResolution(code)


def test_other_cases_of_the_rule_are_unchanged() -> None:
    assert resolve_sector("congé de maternité") == SectorResolution(None)  # nothing: null
    assert resolve_sector("prime dans le bâtiment") == SectorResolution(None, ("btp", CM))
    named = resolve_sector("BTP ou fonderie ?")  # two sectors named: DS1 asks which one
    assert named.code is None and set(named.clarify) == {"btp", FONDERIES}


def test_d30_table_copies_the_new_sector_and_the_new_ambiguity() -> None:
    """The common table (D30) recopies D21: DS1 routing reads it (src/orchestrator)."""
    d30 = json.loads(_D30.read_text(encoding="utf-8"))
    vocab = load_vocabulary()
    row = next(s for s in d30["sectors"] if s["ds2_code"] == FONDERIES)
    mine = next(s for s in vocab["sectors"] if s["code"] == FONDERIES)
    assert row["aliases"] == mine["aliases"] and row["aliases"]  # published, no longer empty
    assert d30["sector_ambiguities"] == vocab["sector_ambiguities"]
