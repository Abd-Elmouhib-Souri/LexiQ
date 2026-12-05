"""D22 + D74 : get_article relit tout ce que search peut citer, et jamais un pointeur.

Sur le corpus committe (D25), donc sans l'archive : la CI le verifie. Les identifiants
-ANX-, -SEC- et les ordinaux au-dela de QUATER etaient refuses par le schema de requete
alors que search les renvoie : une citation qu'on ne peut pas relire n'est pas verifiable.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.legal_retrieval.contract.get_article import get_article
from src.legal_retrieval.contract.handler import handle, validation_errors

_COMMITTED = Path(__file__).resolve().parents[3] / "data" / "processed" / "legal_corpus"
_ARTICLES = _COMMITTED / "legal_articles.jsonl"
V0 = "legal_retrieval.v0"

pytestmark = pytest.mark.skipif(not _ARTICLES.exists(), reason="corpus not committed")


@pytest.fixture
def committed(monkeypatch: pytest.MonkeyPatch) -> dict[str, dict[str, Any]]:
    """Le store live pointe sur le corpus committe ; renvoie ses documents par identifiant."""
    monkeypatch.setenv("DS2_CORPUS_DIR", str(_COMMITTED))
    lignes = _ARTICLES.read_text(encoding="utf-8").splitlines()
    return {d["article_id"]: d for d in map(json.loads, filter(str.strip, lignes))}


@pytest.mark.parametrize("article_id", [
    "CCS-BTP-ANX-1-v1",                        # annexe
    "CCS-ENSEIGNEMENT-PRIVE-SEC-1-v1",         # section
    "CCS-SALLES-CINEMA-ART-47QUINQUIES-v1",    # ordinal au-dela de QUATER
    "CCS-SALLES-CINEMA-ART-47SEXIES-v1",
    "CCS-SAVON-RAFFINAGE-ART-39BIS-1-v1",      # ordinal suivi d'un sous-numero
])
def test_every_citable_form_is_served_with_its_text(
        committed: dict[str, dict[str, Any]], article_id: str) -> None:
    attendu = committed[article_id]
    assert attendu["citable"] is True
    response = get_article({"contract_version": V0, "request_id": "c1", "article_id": article_id})
    assert response["status"] == "ok" and response["mode"] == "live"
    [result] = response["results"]
    assert result["article_id"] == article_id
    assert result["text"] == attendu["text"] and result["text"]
    assert response["citations"] == [result["citation"]]


@pytest.mark.parametrize(("article_id", "doc_kind"), [
    ("CCS-BTP-ANX-1-v1", "annexe"),
    ("CCS-ENSEIGNEMENT-PRIVE-SEC-1-v1", "section"),
    ("CCS-CLERCS-AVOCATS-ART-1-v1", "article"),       # date portee par override D84
])
def test_get_article_carries_the_d74_metadata(
        committed: dict[str, dict[str, Any]], article_id: str, doc_kind: str) -> None:
    attendu = committed[article_id]
    response = get_article({"contract_version": V0, "article_id": article_id})
    assert validation_errors(response, "search_response") == []
    [result] = response["results"]
    assert result["doc_kind"] == attendu["doc_kind"] == doc_kind
    assert result["citable"] is True
    assert result["effective_from_origin"] == attendu["effective_from_origin"]
    assert result["sector"] == attendu["sector"]


def test_live_search_cites_only_citable_documents(committed: dict[str, dict[str, Any]]) -> None:
    """D74 : une question sur la grille des salaires touche des pointeurs ; aucun ne sort."""
    vus = 0
    for query, sector in (("جدول الأجور", "btp"), ("جدول الأجور", None), ("الأجر الأدنى", None)):
        response = handle({"contract_version": V0, "request_id": "c2", "query": query,
                           "sector": sector})
        assert validation_errors(response, "search_response") == []
        for r in response["results"]:
            assert "-PTR-" not in r["article_id"]
            assert r["citable"] is True and r["doc_kind"] != "pointeur"
            assert r["doc_kind"] == committed[r["article_id"]]["doc_kind"]
            assert r["effective_from_origin"] == committed[r["article_id"]]["effective_from_origin"]
            vus += 1
    assert vus > 0, "aucun resultat : le test ne verifierait rien"


def test_version_less_id_serves_the_annex(committed: dict[str, dict[str, Any]]) -> None:
    response = get_article({"contract_version": V0, "article_id": "CCS-BTP-ANX-1"})
    assert [r["article_id"] for r in response["results"]] == ["CCS-BTP-ANX-1-v1"]


def test_source_and_new_ordinal_number(committed: dict[str, dict[str, Any]]) -> None:
    response = get_article({"contract_version": V0, "source_id": "CCS-SAVON-RAFFINAGE",
                            "article": "39BIS-1"})
    assert [r["article_id"] for r in response["results"]] == ["CCS-SAVON-RAFFINAGE-ART-39BIS-1-v1"]


@pytest.mark.parametrize("article_id", ["CCS-BTP-PTR-1-v1", "CCS-BTP-PTR-1"])
def test_a_pointer_is_refused_by_the_contract(
        committed: dict[str, dict[str, Any]], article_id: str) -> None:
    """D74, double verrou : refuse des la requete, et _live l'ecarte de toute facon."""
    assert committed["CCS-BTP-PTR-1-v1"]["doc_kind"] == "pointeur"
    response = get_article({"contract_version": V0, "article_id": article_id})
    assert response["status"] == "refus" and response["refus"]["code"] == "PARAM_INVALIDE"
    assert not response.get("results")


@pytest.mark.parametrize("article_id", ["CCS-BTP-ANX-99-v1", "CCS-ENSEIGNEMENT-PRIVE-SEC-99"])
def test_well_formed_id_absent_from_the_corpus_is_source_manquante(
        committed: dict[str, dict[str, Any]], article_id: str) -> None:
    assert article_id not in committed
    response = get_article({"contract_version": V0, "article_id": article_id})
    assert response["status"] == "refus" and response["refus"]["code"] == "SOURCE_MANQUANTE"
    assert response["refus"]["message_fr"] and response["refus"]["message_ar"]
