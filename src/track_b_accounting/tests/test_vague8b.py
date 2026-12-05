"""Grille de la vague 8, groupe B (D101) : salines.
Lancer depuis la racine du dépôt : pytest src/track_b_accounting/tests/test_vague8b.py

Les valeurs attendues viennent de la double lecture des tableaux et des articles de primes (D101) ; elles sont écrites
ici, pas relues dans data/processed/.

Contrôle de lecture permanent : chaque cellule croît le long des degrés de sa ligne, et d'une ligne à la suivante au même
degré, dans l'ordre imprimé de chaque table (ouvriers : catégories 1 à 7, 8, 9 comparées par cadre). Rapport mensuel /
horaire : 208 sur toutes les lignes, voisin de 260 pour les gardiens des lignes 1 et 2 (observation, D101). Les cellules
à null sont sautées. Une cellule signalée n'est jamais corrigée.
"""

import copy
from decimal import Decimal

import pytest
from conftest import lire_json

from track_b_accounting.calc import Refus, loaders, prime, salaire_base
from track_b_accounting.calc.primes import prime_v1

SAL = "SALINES"
REEL = lire_json("data/processed/salary_grids/salines.json")
D = Decimal
D24 = "2024-06-01"
VERIF = (
    "J'ai vérifié les 347 points de la page de vérification de la vague 8 (document de travail hors dépôt), tous conformes : 8 points de primes "
    "(en toutes lettres, refusées ou citées en note), les 82 cellules non tranchées, les 7 cellules signalées, les 12 "
    "cellules tranchées au zoom, et un échantillon d'une ligne sur trois de chaque tableau. Les autres cellules reposent "
    "sur la double lecture et sur les contrôles (hausse, pas d'indice, pas de la ligne)."
)
VERIF_CAS = (
    "J'ai vérifié sur les images les 13 cas de référence TB-515 à TB-527 de "
    "la page des cas B de la vague 8 (document de travail hors dépôt), tous conformes."
)
POPS = [
    "ouvriers_horaires",
    "ouvriers_mensuels",
    "employes_horaires",
    "employes_mensuels",
    "gardiens_horaires",
    "gardiens_mensuels",
    "maitrise",
    "cadres",
]


def refus(code, f, *a, **k):
    with pytest.raises(Refus) as e:
        f(*a, **k)
    assert e.value.code == code and e.value.message_fr and e.value.message_ar
    return e.value


# --- activation, structure ---------------------------------------------------------------------------------------


def test_activation_registre_et_decision():
    g = REEL
    assert g["_meta"]["secteur_code"] == SAL and g["_meta"]["decision_ref"] == "D101"
    assert loaders.GRILLES[SAL] == "data/processed/salary_grids/salines.json" and SAL in loaders.secteurs_disponibles()
    loaders.valider_grille(copy.deepcopy(g), "salines.json")
    assert (loaders.REPO_ROOT / g["_meta"]["source_file"]).is_file()
    assert f"{VERIF} {VERIF_CAS}" in g["_meta"]["statut_verification"]


def test_huit_populations_24_tables_7056_cellules():
    assert list(REEL["populations"]) == POPS
    assert len(REEL["grilles"]) == 24
    assert sum(len(v) for t in REEL["grilles"] for v in t["valeurs"].values()) == 7056
    assert {t["unite"] for t in REEL["grilles"] if t["population"].endswith("_horaires")} == {"TND/heure"}
    assert {t["unite"] for t in REEL["grilles"] if not t["population"].endswith("_horaires")} == {"TND/mois"}


# --- cellules à null ------------------------------------------------------------------------------------------------

# Lues de la même façon deux fois, contredites par les contrôles (réponse 1 à l'ARRÊT 2) : valeur lue gardée.
SIGNALEES = {
    ("SALINES_EMPLOYES_MENSUELS_2023-01-01", "5", 10): "1137.234",
    ("SALINES_EMPLOYES_MENSUELS_2023-01-01", "11", 10): "1249.120",
    ("SALINES_MAITRISE_2023-01-01", "3", 6): "1334.200",
    ("SALINES_OUVRIERS_MENSUELS_2024-01-01", "7b", 8): "1155.734",
    ("SALINES_EMPLOYES_MENSUELS_2024-01-01", "1", 10): "1014.358",
    ("SALINES_EMPLOYES_MENSUELS_2024-01-01", "14", 2): "1303.227",
}


def _nulles():
    return {
        (t["table_id"], c, j)
        for t in REEL["grilles"]
        for c, v in t["valeurs"].items()
        for j, x in enumerate(v, 1)
        if x is None
    }


def test_cellules_nulles_declarees_53_non_tranchees_et_6_signalees():
    declarees = {
        (t["table_id"], m["categorie"], m["degre"]): m
        for t in REEL["grilles"]
        for m in t.get("cellules_source_manquante", [])
    }
    assert set(declarees) == _nulles() and len(declarees) == 59
    lues = {k: str(m["valeur_lue"]) for k, m in declarees.items() if "valeur_lue" in m}
    assert lues == SIGNALEES
    assert sum("non tranchée" in m["raison"] for m in declarees.values()) == 53


def test_cellule_non_tranchee_refusee_avec_la_lecture_citee():
    e = refus(Refus.SOURCE_MANQUANTE, salaire_base, SAL, "employes_mensuels", "2", 4, "2022-06-01")
    assert "898.124" in e.message_fr and "non tranchée" in e.message_fr


def test_cellule_signalee_refusee_par_le_degre():
    e = refus(Refus.SOURCE_MANQUANTE, salaire_base, SAL, "maitrise", "3", None, "2023-06-01", degre=6)
    assert "1334.200" in e.message_fr


# --- contrôle de croissance et rapport mensuel / horaire ------------------------------------------------------------


def _groupes(tid: str, cats: list[str]) -> list[list[str]]:
    if "_OUVRIERS_" in tid:
        return [
            [c for c in cats if c[0] in "1234567"],
            [c for c in cats if c[0] == "8"],
            [c for c in cats if c[0] == "9"],
        ]
    return [cats]


def non_croissantes(grille: dict) -> list[tuple[str, str, int, str]]:
    out = []
    for t in grille["grilles"]:
        vals = t["valeurs"]
        for cat, v in vals.items():
            for j in range(1, len(v)):
                if v[j] is not None and v[j - 1] is not None and v[j] <= v[j - 1]:
                    out.append((t["table_id"], cat, j + 1, "degres"))
        for g in _groupes(t["table_id"], list(vals)):
            for a, b in zip(g, g[1:]):
                for j, (x, y) in enumerate(zip(vals[a], vals[b]), 1):
                    if x is not None and y is not None and y <= x:
                        out.append((t["table_id"], b, j, "categories"))
    return out


def test_croissance_le_long_des_degres_et_entre_lignes():
    assert non_croissantes(loaders.charger_grille(SAL)) == []


@pytest.mark.parametrize(
    "tid, cat, degre, delta",
    [
        ("SALINES_OUVRIERS_MENSUELS_2021-12-01", "8b", 12, D("-50")),
        ("SALINES_EMPLOYES_HORAIRES_2024-01-01", "9", 3, D("1")),
        ("SALINES_CADRES_2023-01-01", "2", 20, D("-100")),
    ],
)
def test_sensibilite_une_cellule_modifiee_est_detectee(tid, cat, degre, delta):
    g = copy.deepcopy(loaders.charger_grille(SAL))
    t = next(t for t in g["grilles"] if t["table_id"] == tid)
    t["valeurs"][cat][degre - 1] += delta
    assert non_croissantes(g) != []


def test_rapport_mensuel_horaire_208_et_260_pour_les_gardiens_1_et_2():
    tables = {t["table_id"]: t["valeurs"] for t in REEL["grilles"]}
    n = 0
    for tid, h in tables.items():
        if "_HORAIRES_" not in tid:
            continue
        m = tables[tid.replace("_HORAIRES_", "_MENSUELS_")]
        for cat in h:
            cible = D(260) if "_GARDIENS_" in tid and cat in ("1", "2") else D(208)
            for x, y in zip(h[cat], m[cat]):
                if x is not None and y is not None:
                    assert abs(y / x - cible) < D("0.15"), (tid, cat)
                    n += 1
    assert n > 2000


def test_gardiens_260_en_observation_sans_hypothese():
    obs = {(t["table_id"], o["categorie"]) for t in REEL["grilles"] for o in t.get("observations_imprimees", [])}
    assert {c for _, c in obs} == {"1", "2"} and len(obs) == 12
    hyp = " ".join(" ".join(h["fr"]) for h in REEL["hypotheses_grille"].values())
    assert "260" not in hyp


def test_salines_passent_au_controle_de_hausse():
    from test_controle_hausse import GRILLES_UNE_SEULE_TABLE

    assert SAL not in GRILLES_UNE_SEULE_TABLE


# --- salaires --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "pop, cat, annees, date, montant, unite, page",
    [
        ("ouvriers_mensuels", "7a", 50, D24, "1271.329", "TND/mois", 39),
        ("ouvriers_horaires", "1", D("0.5"), "2021-12-01", "3.580", "TND/heure", 33),
        ("employes_mensuels", "17", 20, "2023-06-01", "1375.263", "TND/mois", 37),
        ("gardiens_mensuels", "1", 10, D24, "870.038", "TND/mois", 41),
        ("gardiens_horaires", "1", 10, D24, "3.346", "TND/heure", 41),
    ],
)
def test_salaires_servis(pop, cat, annees, date, montant, unite, page):
    r = salaire_base(SAL, pop, cat, annees, date)
    assert (r.montant, r.unite, r.citations[0].page) == (D(montant), unite, page)


def test_dernier_degre_ouvert():
    a = salaire_base(SAL, "ouvriers_mensuels", "7a", D("45.5"), D24).montant
    assert a == salaire_base(SAL, "ouvriers_mensuels", "7a", 70, D24).montant == D("1271.329")
    assert {b["regle"] for p, b in REEL["au_dela_dernier_degre"].items() if p not in ("maitrise", "cadres")} == {
        "ouvert"
    }


@pytest.mark.parametrize("pop", ["maitrise", "cadres"])
@pytest.mark.parametrize("annees", [D("0.5"), 5, 46, 60])
def test_maitrise_et_cadres_refuses_par_l_anciennete(pop, annees):
    e = refus(Refus.SOURCE_MANQUANTE, salaire_base, SAL, pop, "1", annees, D24)
    assert "1, 3, 5 … 47" in e.message_fr and "contrat v1" in e.message_fr


@pytest.mark.parametrize(
    "pop, cat, degre, date, montant",
    [
        ("maitrise", "2", 5, D24, "1311.029"),
        ("cadres", "4", 24, D24, "2639.741"),
        ("ouvriers_mensuels", "9e", 1, "2023-06-01", "1235.231"),
    ],
)
def test_servis_par_le_degre(pop, cat, degre, date, montant):
    r = salaire_base(SAL, pop, cat, None, date, degre=degre)
    assert r.montant == D(montant) and r.detail["degre_declare"] is True


def test_ambiguite_expliquee_dans_l_hypothese_de_la_maitrise():
    h = " ".join(salaire_base(SAL, "maitrise", "2", None, D24, degre=5).detail["hypotheses"])
    assert "début ou comme la fin" in h and "réponse Q6" in h


def test_refus_avant_le_premier_tableau():
    e = refus(Refus.SOURCE_MANQUANTE, salaire_base, SAL, "gardiens_horaires", "3", 2, "2021-11-30")
    assert "2021-12-01" in e.message_fr


@pytest.mark.parametrize("cat", ["1", "7a"])
def test_population_obligatoire(cat):
    refus(Refus.PARAM_INVALIDE, salaire_base, SAL, None, cat, D("0.5"), D24)


# --- primes ---------------------------------------------------------------------------------------------------------

OUI = {"condition_remplie": True}
PRIMES = [
    ("prime_transport", "2022-06-01", {"groupe": "execution_maitrise"}, "3.569", "TND/jour"),
    ("prime_transport", D24, {"groupe": "cadres"}, "4.363", "TND/jour"),
    ("prime_panier", "2023-06-01", {}, "1.352", "TND/jour"),
    ("prime_presence", "2022-06-01", {}, "6.910", "TND/mois"),
    ("prime_presence", D24, {}, "7.874", "TND/mois"),
    ("prime_risque_humidite", D24, OUI, "0.513", "TND/jour"),
    ("prime_salete", D24, OUI, "0.430", "TND/jour"),
    ("prime_deplacement_ouvriers_petit_dejeuner", D24, {"groupe": "service_transport_tunis"}, "2.333", "TND/repas"),
    ("prime_deplacement_ouvriers_petit_dejeuner", D24, {"groupe": "hors_service_interieur"}, "1.933", "TND/repas"),
    ("prime_deplacement_ouvriers_nuitee", D24, {"groupe": "service_transport_interieur"}, "2.709", "TND/nuitee"),
    ("prime_deplacement_employes_nuitee", D24, {"groupe": "hors_service_tunis"}, "4.500", "TND/nuitee"),
    ("prime_naissance", D24, {}, "30.000", "TND/versement"),
    ("prime_logement", D24, {}, "92.800", "TND/mois"),
    ("prime_ferrocyanure", D24, OUI, "0.500", "TND/4_heures"),
    ("aide_aid_el_fitr", D24, {}, "113.000", "TND/versement"),
    ("aide_aid_el_fitr_par_enfant", D24, OUI, "5.000", "TND/enfant"),
    ("aide_aid_el_adha", D24, {}, "118.000", "TND/versement"),
    ("prime_controle_marche", D24, OUI, "0.128", "TND/jour"),
    ("prime_controle_port_arme", D24, OUI, "1.250", "TND/mois"),
    ("prime_tresorerie", D24, OUI, "15.000", "TND/mois"),
    ("prime_administration", D24, OUI, "0.446", "TND/jour"),
    ("prime_informatique", D24, OUI, "10.000", "TND/mois"),
]


@pytest.mark.parametrize("code, date, params, montant, unite", PRIMES)
def test_primes_servies(code, date, params, montant, unite):
    r = prime(SAL, code, date, **params)
    assert (r.montant, r.unite) == (D(montant), unite)


def test_nombre_de_montants_de_primes():
    n = sum(
        len(p.get("montants", [None])) * max(1, len(set(p.get("montants", [{}])[0]) - {"effective_date", "montant"}))
        for p in REEL["primes"]
    )
    # 47 montants imprimés : poussière (0,0204) servie en v1 seulement ; saleté de 380 millimes sans date de début.
    assert n == 45


def test_poussiere_quatre_decimales_servie_en_v1_seulement():
    e = refus(Refus.SOURCE_MANQUANTE, prime, SAL, "prime_poussiere", D24)
    assert "0,0204" in e.message_fr
    r = prime_v1(SAL, "prime_poussiere", D24, condition_remplie=True)
    assert r.montant == D("0.0204") and r.unite == "TND/heure"


def test_presence_un_code_mensuel_equivalent_journalier_en_note():
    r = prime(SAL, "prime_presence", D24)
    assert "0,303" in r.detail["note"]
    assert not any(p["code"].startswith("prime_presence_") for p in REEL["primes"])


def test_salete_avant_mai_2010_non_servie():
    refus(Refus.SOURCE_MANQUANTE, prime, SAL, "prime_salete", "2010-04-30", condition_remplie=True)


@pytest.mark.parametrize(
    "code, motif",
    [
        ("bareme_ensachage", "Q7"),
        ("bareme_recolte", "Q7"),
        ("bareme_chargement_navires", "دينار واحد عن كل فريق"),
        ("prime_productivite", "88 %"),
        ("prime_lait", "litre"),
        ("sel_en_nature", "en nature"),
    ],
)
def test_primes_non_couvertes(code, motif):
    e = refus(Refus.SOURCE_MANQUANTE, prime, SAL, code, D24)
    assert motif in e.message_fr
