"""Le secteur d'un document de l'archive est le code de la table, pas un libelle.

POURQUOI CE TEST EXISTE. search/bm25.py ne garde, pour une question posee avec
`sector="btp"`, que les documents dont `sector` vaut "btp" ou None. Le condense
porte son secteur en toutes lettres (« البناء والأشغال العامة ») : recopie tel
quel, il ne vaut aucun code, et toute recherche sectorielle tombe en refus. La
convention-cadre generale, elle, doit rester a None pour accompagner tous les
secteurs, comme dans l'ancien corpus.

Aucun corpus ni archive n'est lu : les condenses sont ecrits a la main. Seules
les tables du depot (archive_sources.v0.json, sectors.v0.json) sont lues, pour
verrouiller leur accord.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from src.legal_retrieval.corpus import ingest_archive, ingest_sections
from src.legal_retrieval.corpus.ingest_archive import (
    TABLE,
    Heritage,
    HeritageAbsent,
    heritage,
    lire_condense,
    main,
    run,
    verifier_codes,
    verifier_heritage,
)

_ROOT = Path(__file__).resolve().parents[3]
_D30 = _ROOT / "src" / "shared" / "sectors" / "sectors.v0.json"


def _condense(dossier: Path, nom: str = "test", type_: str = "sectoral_convention") -> Path:
    """Un article, une annexe, une section, un pointeur ; secteur en libelle arabe."""
    chemin = dossier / f"{nom}.json"
    chemin.write_text(json.dumps({
        "type": type_,
        "sector": "البناء والأشغال العامة",
        "original_convention": {"signed_date": "1975-01-01"},
        "articles": [{"number": "1", "text": "نص", "pages": [1]}],
        "annexes": [{"title": "ملحق عدد 1", "text": "جدول", "pages": [2]}],
        "other_sections": [{"title": "أحكام ختامية", "text": "نص", "pages": [3]}],
        "excluded_salary_tables": [{"title": "جدول الأجور", "pages": [4]}],
    }, ensure_ascii=False), encoding="utf-8")
    return chemin


def _lire(tmp_path: Path, entree: dict, type_: str = "sectoral_convention"):
    source, documents, _, _ = lire_condense(_condense(tmp_path, type_=type_), entree)
    assert {d.doc_kind.value for d in documents} == {"article", "annexe", "section", "pointeur"}
    return source, documents


def test_documents_et_fiche_portent_le_ds2_code(tmp_path):
    source, documents = _lire(tmp_path, {"source_id": "CCS-BTP", "ds2_code": "btp"})
    assert [d.sector for d in documents] == ["btp"] * 4
    assert source.sector == "btp"


def test_cc_cadre_sans_secteur(tmp_path):
    source, documents = _lire(tmp_path, {"source_id": "CC-CADRE", "ds2_code": "cadre"},
                              type_="framework_convention")
    assert [d.sector for d in documents] == [None] * 4
    assert source.sector is None


def test_cadre_agricole_garde_son_code(tmp_path):
    source, documents = _lire(
        tmp_path, {"source_id": "CC-CADRE-AGRICOLE", "ds2_code": "cadre_agricole"},
        type_="framework_convention")
    assert [d.sector for d in documents] == ["cadre_agricole"] * 4
    assert source.sector == "cadre_agricole"


def test_run_refuse_une_entree_de_table_sans_code(tmp_path):
    archive = tmp_path / "json"
    archive.mkdir()
    _condense(archive, nom="btp")
    table = tmp_path / "table.json"
    table.write_text(json.dumps({"sources": [{"digest": "btp", "source_id": "CCS-BTP"}]}),
                     encoding="utf-8")
    with pytest.raises(SystemExit):
        run(archive, tmp_path / "out", table, ancien_input=tmp_path / "absent")


def test_run_ecrit_le_code_de_la_table(tmp_path):
    archive = tmp_path / "json"
    archive.mkdir()
    _condense(archive, nom="btp")
    _condense(archive, nom="cadre", type_="framework_convention")
    table = tmp_path / "table.json"
    table.write_text(json.dumps({"sources": [
        {"digest": "btp", "source_id": "CCS-BTP", "ds2_code": "btp"},
        {"digest": "cadre", "source_id": "CC-CADRE", "ds2_code": "cadre"},
    ]}), encoding="utf-8")
    sortie = tmp_path / "out"
    run(archive, sortie, table, ancien_input=tmp_path / "absent")

    lignes = [json.loads(l) for l in
              (sortie / "legal_articles.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {(d["source_id"], d["sector"]) for d in lignes} == {
        ("CCS-BTP", "btp"), ("CC-CADRE", None)}
    fiches = json.loads((sortie / "legal_sources.json").read_text(encoding="utf-8"))
    assert {(f["source_id"], f["sector"]) for f in fiches} == {
        ("CCS-BTP", "btp"), ("CC-CADRE", None)}


# ----------------------------------------- controle des codes de la table, run()

def _table(tmp_path: Path, sources: list[dict]) -> Path:
    archive = tmp_path / "json"
    archive.mkdir()
    for e in sources:
        _condense(archive, nom=e["digest"])
    table = tmp_path / "table.json"
    table.write_text(json.dumps({"sources": sources}, ensure_ascii=False), encoding="utf-8")
    return table


@pytest.mark.parametrize("code", [
    "البناء",        # arabe
    "   ",          # espaces
    "BTP",          # majuscules
    "btp ",         # espace final
    "btp\n",        # fin de ligne : fullmatch, pas « $ »
    "1btp",         # chiffre en tete
    "btp-public",   # tiret
])
def test_run_refuse_un_code_hors_format(tmp_path, code):
    table = _table(tmp_path, [{"digest": "btp", "source_id": "CCS-BTP", "ds2_code": code}])
    with pytest.raises(SystemExit, match=r"CCS-BTP ds2_code .* hors format"):
        run(tmp_path / "json", tmp_path / "out", table, ancien_input=tmp_path / "absent")
    assert not (tmp_path / "out").exists()      # refus avant toute ecriture


def test_run_refuse_un_code_partage(tmp_path):
    table = _table(tmp_path, [
        {"digest": "a", "source_id": "CCS-A", "ds2_code": "btp"},
        {"digest": "b", "source_id": "CCS-B", "ds2_code": "btp"},
    ])
    with pytest.raises(SystemExit, match="CCS-B partage le ds2_code 'btp' avec CCS-A"):
        run(tmp_path / "json", tmp_path / "out", table, ancien_input=tmp_path / "absent")


def test_cc_cadre_dispense_de_code():
    verifier_codes([{"source_id": "CC-CADRE"}, {"source_id": "CCS-BTP", "ds2_code": "btp"}])


def test_table_actuelle_passe_le_controle():
    """Aucun rejet a tort : les 55 codes de la table livree (hors CC-CADRE) passent."""
    sources = json.loads(TABLE.read_text(encoding="utf-8"))["sources"]
    assert sum(e["source_id"] != "CC-CADRE" for e in sources) == 55
    verifier_codes(sources)


# ------------------------------------------------ heritage : SMIG-GRILLE (D73)

def _ligne(source_id: str) -> str:
    return json.dumps({"article_id": f"{source_id}-ART-1-v1", "source_id": source_id})


def test_heritage_memes_sources_dans_les_trois_fichiers():
    verifier_heritage(Heritage([_ligne("SMIG-GRILLE")], [{"source_id": "SMIG-GRILLE"}],
                               [{"source_id": "SMIG-GRILLE"}]))
    verifier_heritage(Heritage([], [], []))


@pytest.mark.parametrize("h, fichier", [
    (Heritage([_ligne("SMIG-GRILLE")], [], [{"source_id": "SMIG-GRILLE"}]),
     "legal_sources.json"),                                   # article sans fiche
    (Heritage([_ligne("SMIG-GRILLE")], [{"source_id": "SMIG-GRILLE"}], []),
     "avenants.json"),
    (Heritage([], [{"source_id": "SMIG-GRILLE"}], [{"source_id": "SMIG-GRILLE"}]),
     "legal_articles.jsonl"),                                 # fiche sans article
])
def test_heritage_sources_differentes_refusees(h, fichier):
    with pytest.raises(SystemExit, match=rf"SMIG-GRILLE absente\(s\) de {re.escape(fichier)}"):
        verifier_heritage(h)


@pytest.mark.parametrize("h, message", [
    (Heritage([json.dumps({"article_id": "X"})], [{}], [{}]),           # un dans chacun
     "element 1 de legal_articles.jsonl sans source_id"),
    (Heritage([_ligne("SMIG-GRILLE"), json.dumps({"article_id": "X"})],
              [{"source_id": "SMIG-GRILLE"}], [{"source_id": "SMIG-GRILLE"}]),
     "element 2 de legal_articles.jsonl sans source_id"),
    (Heritage([_ligne("SMIG-GRILLE")], [{"source_id": "SMIG-GRILLE"}, {"source_id": ""}],
              [{"source_id": "SMIG-GRILLE"}]),
     "element 2 de legal_sources.json sans source_id"),
    (Heritage([_ligne("SMIG-GRILLE")], [{"source_id": "SMIG-GRILLE"}],
              [{"source_id": "SMIG-GRILLE"}, {"source_id": None}]),
     "element 2 de avenants.json sans source_id"),
])
def test_heritage_element_sans_source_id_refuse(h, message):
    with pytest.raises(SystemExit, match=re.escape(message)):
        verifier_heritage(h)


@pytest.mark.parametrize("manquant", ["legal_articles.jsonl", "legal_sources.json",
                                      "avenants.json"])
def test_heritage_fichier_non_produit_message_explicite(tmp_path, monkeypatch, manquant):
    """L'ancien chemin a tourne sans produire un fichier : SystemExit qui le nomme,
    pas un FileNotFoundError brut."""
    def faux_run(_entree, sortie, _pdf):
        for nom in ("legal_articles.jsonl", "legal_sources.json", "avenants.json"):
            if nom != manquant:
                (sortie / nom).write_text("[]" if nom.endswith(".json") else "",
                                          encoding="utf-8")
    monkeypatch.setattr(ingest_sections, "run", faux_run)
    ancien = tmp_path / "txt"
    ancien.mkdir()
    with pytest.raises(SystemExit, match=f"sans produire {re.escape(manquant)}"):
        heritage(set(), ancien, tmp_path / "pdf")


def test_heritage_absent_avertit(tmp_path):
    with pytest.warns(HeritageAbsent, match="SMIG-GRILLE"):
        assert heritage(set(), tmp_path / "absent", tmp_path / "pdf") == Heritage([], [], [])


def test_avertissement_designe_l_appelant_de_run(tmp_path):
    """stacklevel=3 : l'avertissement pointe la ligne qui a appele run(), pas run()."""
    table = _table(tmp_path, [{"digest": "btp", "source_id": "CCS-BTP", "ds2_code": "btp"}])
    with pytest.warns(HeritageAbsent) as releves:
        run(tmp_path / "json", tmp_path / "out", table, ancien_input=tmp_path / "absent")
    assert Path(releves[0].filename) == Path(__file__)


# --------------------------------------------- ligne de commande : main() (D73)

def _argv(tmp_path: Path, *extra: str) -> list[str]:
    table = _table(tmp_path, [{"digest": "btp", "source_id": "CCS-BTP", "ds2_code": "btp"}])
    return ["--archive", str(tmp_path / "json"), "--table", str(table),
            "--output", str(tmp_path / "out"), "--ancien-input", str(tmp_path / "absent"),
            *extra]


def _lignes_de_l_appel_run_dans_main() -> range:
    """Lignes de l'instruction `rapports = run(...)` de main(), lues par ast : un
    numero de ligne ecrit en dur casserait au premier ajout dans le module."""
    arbre = ast.parse(Path(ingest_archive.__file__).read_text(encoding="utf-8"))
    fonction = next(n for n in arbre.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    (appel,) = [n for n in ast.walk(fonction) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name) and n.func.id == "run"]
    assert appel.end_lineno is not None
    return range(appel.lineno, appel.end_lineno + 1)


def test_cli_sans_heritage_echoue(tmp_path):
    with pytest.raises(SystemExit) as refus:
        main(_argv(tmp_path))
    message = refus.value.code
    assert isinstance(message, str)                     # code de sortie non nul (1)
    assert str((tmp_path / "absent").resolve()) in message        # chemin absolu resolu
    assert f"repertoire courant : {Path.cwd()}" in message
    assert "SMIG-GRILLE" in message and "--accepter-sans-heritage" in message
    assert not (tmp_path / "out").exists()              # refus avant toute ecriture


def test_cli_accepter_sans_heritage_reussit_avec_avertissement(tmp_path):
    with pytest.warns(HeritageAbsent, match="SMIG-GRILLE") as releves:
        main(_argv(tmp_path, "--accepter-sans-heritage"))   # retour normal : code 0
    # l'appelant de run() est main() : meme fichier ET ligne de l'appel run(...),
    # ce que stacklevel=2 (ligne interne de run()) ne donnerait pas
    assert Path(releves[0].filename) == Path(ingest_archive.__file__)
    assert releves[0].lineno in _lignes_de_l_appel_run_dans_main()
    lignes = (tmp_path / "out" / "legal_articles.jsonl").read_text(encoding="utf-8")
    assert {json.loads(l)["source_id"] for l in lignes.splitlines()} == {"CCS-BTP"}


def test_cli_transmet_ancien_pdf(tmp_path, monkeypatch):
    recu = {}

    def espion(*args, **kwargs):
        recu.update(kwargs)
        return []
    monkeypatch.setattr(ingest_archive, "run", espion)
    ancien = tmp_path / "txt"
    ancien.mkdir()
    # --output temporaire : jamais la sortie par defaut, le corpus versionne,
    # meme si l'espion venait a ne plus remplacer run()
    main(["--archive", str(tmp_path), "--ancien-input", str(ancien),
          "--ancien-pdf", str(tmp_path / "pdf_a_moi"), "--output", str(tmp_path / "out")])
    assert recu["ancien_pdf"] == tmp_path / "pdf_a_moi"


_RAW_TXT = _ROOT / "data" / "raw" / "txt"


@pytest.mark.skipif(not _RAW_TXT.exists(), reason="data/raw/txt absent")
def test_heritage_reprend_fiche_et_historique_avec_les_articles(tmp_path):
    """Une source reprise de l'ancien chemin a sa fiche dans legal_sources.json et
    son historique dans avenants.json : 57 sources = 57 fiches. Lit data/raw
    (versionne), jamais l'archive : l'archive vide ne laisse que l'heritage."""
    archive = tmp_path / "json"
    archive.mkdir()
    sortie = tmp_path / "out"
    run(archive, sortie, TABLE, ancien_input=_RAW_TXT, ancien_pdf=_ROOT / "data" / "raw" / "pdf")

    lignes = [json.loads(l) for l in
              (sortie / "legal_articles.jsonl").read_text(encoding="utf-8").splitlines()]
    fiches = json.loads((sortie / "legal_sources.json").read_text(encoding="utf-8"))
    historiques = json.loads((sortie / "avenants.json").read_text(encoding="utf-8"))
    assert {d["source_id"] for d in lignes} == {"SMIG-GRILLE"}
    assert [f["source_id"] for f in fiches] == ["SMIG-GRILLE"]
    assert [h["source_id"] for h in historiques] == ["SMIG-GRILLE"]
    assert fiches[0]["sector"] is None


# ------------------------------------------- accord des tables du depot (D21, D30)

def test_table_archive_porte_les_codes_d30():
    """Les 7 secteurs deja publies gardent leur code a l'identique : c'est sur
    lui que DS1 (vocabulaire D21) et DS5 (table D30) appellent la recherche."""
    archive = {e["source_id"]: e["ds2_code"]
               for e in json.loads(TABLE.read_text(encoding="utf-8"))["sources"]}
    d30 = {s["source_id"]: s["ds2_code"]
           for s in json.loads(_D30.read_text(encoding="utf-8"))["sectors"]}
    assert {sid: archive.get(sid) for sid in d30} == d30


def test_table_archive_codes_uniques():
    codes = [e["ds2_code"] for e in json.loads(TABLE.read_text(encoding="utf-8"))["sources"]]
    assert all(codes) and len(codes) == len(set(codes))
