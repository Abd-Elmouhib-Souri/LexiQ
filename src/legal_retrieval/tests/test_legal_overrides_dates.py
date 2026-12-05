"""Overrides de dates d'effet (overrides.v0.json, D84).

POURQUOI CE TEST EXISTE. Un override pose a la main une date que la source ne
donne pas. C'est une hypothese : elle ne doit jamais remplacer une date
calculee, jamais se faire passer pour une date lue dans la convention, et ne
toucher que les articles. Une date inventee qui passerait pour confirmee,
accompagnee d'une citation d'article, est le pire cas pour un assistant
juridique.

Aucun corpus n'est lu : les condenses sont ecrits a la main. Seul le vrai
overrides.v0.json est lu, pour verrouiller l'entree des clercs d'avocats.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from src.legal_retrieval.corpus.ingest_archive import (
    OVERRIDES,
    charger_overrides,
    lire_condense,
    run,
)

CLERCS = "CCS-CLERCS-AVOCATS"
D84 = (date(2014, 5, 1), "override:hypothese:D84")


def _overrides(tmp_path, **entree):
    """Un overrides.v0.json d'une seule entree, valide sauf ce que `entree` change."""
    o = {"source_id": "CCS-TEST", "doc_kind": "article",
         "effective_from": "2014-05-01", "effective_from_origin": "override:hypothese:D84"}
    o.update(entree)
    chemin = tmp_path / "overrides.json"
    chemin.write_text(json.dumps({"overrides": [o]}), encoding="utf-8")
    return chemin


def _condense(tmp_path, articles, convention=None, nom="test"):
    """`articles` : couples (numero brut, notes) ; une annexe et un pointeur sans date."""
    chemin = tmp_path / f"{nom}.json"
    chemin.write_text(json.dumps({
        "original_convention": convention or {},
        "amendments": [{"number": 5, "effective_date": "2015-05-01"}],
        "articles": [{"number": numero, "text": "نص", "pages": [1], "footnotes": notes}
                     for numero, notes in articles],
        "annexes": [{"title": "ملحق عدد 1", "text": "جدول", "pages": [12]}],
        "excluded_salary_tables": [{"title": "جدول الأجور", "pages": [12]}],
    }, ensure_ascii=False), encoding="utf-8")
    return chemin


# ------------------------------------- 1. jamais a la place d'une date calculee

def test_override_ne_remplace_jamais_une_date_calculee(tmp_path):
    chemin = _condense(tmp_path, [
        ("1", ["نقح بالملحق التعديلي عدد 5"]),   # date de l'avenant 5
        ("2", ["نقح بالملحق عدد 4"]),             # mention non reconnue : None
        ("3", None),                               # rien, convention sans date : None
    ])
    _, documents, _, rapport = lire_condense(chemin, {"source_id": "CCS-TEST"}, D84)
    a1, a2, a3 = documents[:3]
    assert (a1.effective_from, a1.effective_from_origin) == (date(2015, 5, 1), "avenant:5")
    assert (a2.effective_from, a2.effective_from_origin) == D84
    assert (a3.effective_from, a3.effective_from_origin) == D84
    # les articles poses par override restent dans sans_date, et y sont marques
    assert rapport["sans_date"] == ["CCS-TEST-ART-2-v1", "CCS-TEST-ART-3-v1"]
    assert rapport["date_par_override"] == ["CCS-TEST-ART-2-v1", "CCS-TEST-ART-3-v1"]


def test_override_sans_effet_quand_la_convention_est_datee(tmp_path):
    chemin = _condense(tmp_path, [("1", None)], convention={"signed_date": "1977-03-01"})
    _, documents, _, rapport = lire_condense(chemin, {"source_id": "CCS-TEST"}, D84)
    assert (documents[0].effective_from, documents[0].effective_from_origin) == (
        date(1977, 3, 1), "convention")
    assert rapport["sans_date"] == [] and rapport["date_par_override"] == []


def test_sans_override_rien_ne_change(tmp_path):
    chemin = _condense(tmp_path, [("1", None)])
    _, documents, _, rapport = lire_condense(chemin, {"source_id": "CCS-TEST"})
    assert (documents[0].effective_from, documents[0].effective_from_origin) == (None, None)
    assert rapport["sans_date"] == ["CCS-TEST-ART-1-v1"]
    assert rapport["date_par_override"] == []


# ------------------------------- 2. et 3. une origine qui se ferait passer pour lue

@pytest.mark.parametrize("origine", [
    "convention",
    "override:convention",
    "override:hypothese:convention",
    "override:hypothese_convention",
    "override:Convention:D84",
])
def test_origine_contenant_convention_refusee(tmp_path, origine):
    with pytest.raises(SystemExit):
        charger_overrides(_overrides(tmp_path, effective_from_origin=origine))


@pytest.mark.parametrize("origine", [
    "hypothese:D84",
    "avenant:5",
    "",
    "Override:hypothese:D84",
    " override:hypothese:D84",
    "overrides:hypothese:D84",
])
def test_origine_sans_prefixe_override_refusee(tmp_path, origine):
    with pytest.raises(SystemExit):
        charger_overrides(_overrides(tmp_path, effective_from_origin=origine))


# ------------------------------------------------- 4. les articles seulement

@pytest.mark.parametrize("doc_kind", ["annexe", "pointeur", "section", "ARTICLE", ""])
def test_doc_kind_autre_qu_article_refuse(tmp_path, doc_kind):
    with pytest.raises(SystemExit):
        charger_overrides(_overrides(tmp_path, doc_kind=doc_kind))


def test_entree_valide_acceptee(tmp_path):
    assert charger_overrides(_overrides(tmp_path)) == {"CCS-TEST": D84}


# --------------------------------------- 5. les clercs d'avocats, de bout en bout

def test_fichier_reel_porte_l_hypothese_d84_des_clercs():
    assert charger_overrides(OVERRIDES) == {CLERCS: D84}


def test_les_47_clercs_recoivent_d84_annexe_et_pointeur_non(tmp_path):
    """Forme du condense des clercs : 47 articles sans aucune mention, convention
    sans date ni JORT, une annexe et un pointeur. Le vrai overrides.v0.json passe
    par run(), comme en production."""
    archive = tmp_path / "json"
    archive.mkdir()
    _condense(archive, [(str(n), None) for n in range(1, 48)], nom="clercs")
    table = tmp_path / "table.json"
    # ds2_code : run() refuse une entree de table sans code (secteur, D21/D30)
    table.write_text(json.dumps({"sources": [{"digest": "clercs", "source_id": CLERCS,
                                              "ds2_code": "clercs_avocats"}]}),
                     encoding="utf-8")
    sortie = tmp_path / "out"

    (rapport,) = run(archive, sortie, table, ancien_input=tmp_path / "absent",
                     overrides_path=OVERRIDES)

    lignes = [json.loads(l) for l in
              (sortie / "legal_articles.jsonl").read_text(encoding="utf-8").splitlines()]
    articles = [d for d in lignes if d["doc_kind"] == "article"]
    autres = {d["doc_kind"]: d for d in lignes if d["doc_kind"] != "article"}

    assert len(articles) == 47
    assert {(d["effective_from"], d["effective_from_origin"]) for d in articles} == {
        ("2014-05-01", "override:hypothese:D84")}
    assert all(d["modified"] is False for d in articles)
    assert set(autres) == {"annexe", "pointeur"}
    for d in autres.values():
        assert (d["effective_from"], d["effective_from_origin"]) == (None, None)

    ids = [f"{CLERCS}-ART-{n}-v1" for n in range(1, 48)]
    assert rapport["sans_date"] == ids
    assert rapport["date_par_override"] == ids
