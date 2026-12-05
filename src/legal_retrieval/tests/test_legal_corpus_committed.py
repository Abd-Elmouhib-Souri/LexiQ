"""D25 : le corpus committe est celui que produit l'archive, et il ne bouge pas sans decision.

L'archive Tradrly est confidentielle et hors depot : l'anti-derive ne tourne que si
`DS2_ARCHIVE_JSON` designe son dossier `json/`. Le contenu, lui, est verifie sans
l'archive par des empreintes figees, et les comptes par lecture du corpus committe,
pour que la CI controle les deux.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path

import pytest

from src.legal_retrieval.corpus.ingest_archive import run
from src.legal_retrieval.graph.build import GRAPH_FILE, build_graph

_ROOT = Path(__file__).resolve().parents[3]
_RAW_TXT = _ROOT / "data" / "raw" / "txt"
_RAW_PDF = _ROOT / "data" / "raw" / "pdf"
_COMMITTED = _ROOT / "data" / "processed" / "legal_corpus"
# ingestion_report.json n'en fait pas partie : il n'est pas committe
_FILES = ("legal_articles.jsonl", "legal_sources.json", "avenants.json")
_ARCHIVE = os.environ.get("DS2_ARCHIVE_JSON")

# Empreintes du contenu committe, fins de ligne ramenees a LF : Git stocke en LF, et
# l'arbre de travail est en CRLF ou en LF selon core.autocrlf. A mettre a jour, dans le
# meme commit, a chaque reconstruction assumee du corpus.
_FROZEN_LF_SHA256 = {
    "legal_articles.jsonl": "4be275c555d280de4ddc6939e69c6fdf86d2e1ec979d97b477d1a0e06c4384bf",
    "legal_sources.json": "fd1a3acdad69480930be1bbc0f2bd36e8ac47e258389679c792d4ef309dd120a",
    "avenants.json": "5a3880f3baed550bcfe32bb2a7a2481e48ad140e7f8eb9a71c422c236fd4c72f",
}
_FROZEN_GRAPH_LF_SHA256 = "97503bd82c3bcb1ddffe39358fde5aab8b0391a95547581e41e6e654c2bb5cef"
_TRUNCATED_EXTERNAL = re.compile(r"^EXTERNAL:(?:DECRET-LOI|DECRET|LOI)-\d$")


def _lf_sha256(chemin: Path) -> str:
    return hashlib.sha256(chemin.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _documents() -> list[dict]:
    lignes = (_COMMITTED / _FILES[0]).read_text(encoding="utf-8").splitlines()
    return [json.loads(ligne) for ligne in lignes if ligne.strip()]


@pytest.mark.skipif(not (_COMMITTED / _FILES[0]).exists(), reason="corpus not committed")
def test_committed_corpus_matches_frozen_hashes() -> None:
    for name in _FILES:
        assert _lf_sha256(_COMMITTED / name) == _FROZEN_LF_SHA256[name], (
            f"{name} a change : si la reconstruction est assumee, mettre a jour "
            "_FROZEN_LF_SHA256 et les comptes dans le meme commit")


@pytest.mark.skipif(not _ARCHIVE, reason="DS2_ARCHIVE_JSON non defini : archive hors depot")
def test_committed_corpus_equals_a_fresh_ingestion_of_the_archive(tmp_path: Path) -> None:
    assert _ARCHIVE is not None
    archive = Path(_ARCHIVE)
    assert archive.is_dir(), f"DS2_ARCHIVE_JSON ne designe pas un dossier : {archive}"
    # chemins absolus : lance hors de la racine, le lecteur perdrait SMIG-GRILLE
    assert _RAW_TXT.exists(), "data/raw/txt absent : SMIG-GRILLE (D73) serait perdue"
    run(archive, tmp_path, ancien_input=_RAW_TXT, ancien_pdf=_RAW_PDF)
    for name in _FILES:
        assert _lf_sha256(_COMMITTED / name) == _lf_sha256(tmp_path / name), (
            f"{name} n'est plus a jour : relancer python -m "
            "src.legal_retrieval.corpus.ingest_archive --archive <json> puis commiter")


@pytest.mark.skipif(not (_COMMITTED / _FILES[0]).exists(), reason="corpus not committed")
def test_committed_corpus_is_the_reference_size() -> None:
    """Comptes de reference du 21/11 (SUPERVISEUR_DS2.md, D90), dates corrigees par D84 et D90 ;
    ne changent qu'avec une decision."""
    documents = _documents()
    sources = json.loads((_COMMITTED / _FILES[1]).read_text(encoding="utf-8"))

    assert len(documents) == 3743
    assert Counter(d["doc_kind"] for d in documents) == {
        "article": 3355, "pointeur": 256, "annexe": 121, "section": 11}
    assert len({d["source_id"] for d in documents}) == 57
    assert len(sources) == 57

    citables = [d for d in documents if d["citable"]]
    assert len(citables) == 3487
    assert sum(1 for d in citables if d.get("effective_from")) == 3445


@pytest.mark.skipif(not (_COMMITTED / _FILES[0]).exists(), reason="corpus not committed")
def test_modified_articles_dated_at_signature_stay_at_13() -> None:
    """Critere d'acceptation de D90 : un article declare modifie qui porte la date de
    signature de sa convention a une date fausse. Le chiffre ne doit pas monter."""
    signature = {s["source_id"]: s.get("effective_date") for s in
                 json.loads((_COMMITTED / _FILES[1]).read_text(encoding="utf-8"))}
    suspects = [d for d in _documents()
                if d["doc_kind"] == "article" and d.get("modified") is True
                and d.get("effective_from")
                and d["effective_from"] == signature.get(d["source_id"])
                and d.get("effective_from_origin") == "convention"]
    assert len(suspects) == 13


@pytest.mark.skipif(not (_COMMITTED / GRAPH_FILE).exists(), reason="graph not built")
def test_committed_graph_matches_frozen_hash_and_counts() -> None:
    """Graphe juridique construit sur les 57 sources / 3 743 articles, empreinte LF figee."""
    graph_path = _COMMITTED / GRAPH_FILE
    assert _lf_sha256(graph_path) == _FROZEN_GRAPH_LF_SHA256, (
        "legal_graph.json a change : si la reconstruction est assumee, mettre a jour "
        "_FROZEN_GRAPH_LF_SHA256 et les compteurs de reference")
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    node_types = Counter(n["type"] for n in graph["nodes"])
    edge_types = Counter(e["type"] for e in graph["edges"])
    node_ids = {n["id"] for n in graph["nodes"]}

    assert node_types["SOURCE"] == 57
    assert node_types["SECTOR"] == 55
    assert node_types["ARTICLE"] >= 3743
    assert node_types["ARTICLE"] == 3743
    assert node_types["AVENANT"] == 713
    assert node_types["EXTERNAL"] == 69
    assert edge_types == {
        "APPARTIENT_A": 3743,
        "CITE": 1168,
        "AVENANT_DE": 713,
        "MENTIONNE_AVENANT": 186,
        "S_APPLIQUE_AU_SECTEUR": 163,
        "ABROGE": 4,
    }
    assert all(e["from"] in node_ids and e["to"] in node_ids for e in graph["edges"])
    assert "EXTERNAL:DECRET-1" not in node_ids
    assert "EXTERNAL:DECRET-5" not in node_ids
    assert not any(_TRUNCATED_EXTERNAL.match(nid) for nid in node_ids)
    for bare in ("EXTERNAL:DECRET-328", "EXTERNAL:DECRET-503",
                 "EXTERNAL:DECRET-691", "EXTERNAL:LOI-27"):
        assert bare not in node_ids


@pytest.mark.skipif(not (_COMMITTED / _FILES[0]).exists(), reason="corpus not committed")
def test_committed_graph_is_deterministic(tmp_path: Path) -> None:
    """Reconstruire le graphe sur le corpus committe produit exactement la meme empreinte."""
    graph, _ = build_graph(_COMMITTED)
    rebuilt = tmp_path / GRAPH_FILE
    rebuilt.write_text(
        json.dumps(graph.to_json(), ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    assert _lf_sha256(rebuilt) == _FROZEN_GRAPH_LF_SHA256
