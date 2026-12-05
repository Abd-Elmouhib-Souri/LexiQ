# Track B — module comptable (DS5)

## Ce que fait Track B

Track B calcule les montants de paie fixés par les conventions collectives sectorielles tunisiennes : le **salaire
de base conventionnel**, les **primes à montant fixe** et le **SMIG**. Il vérifie aussi une fiche de paie ligne par
ligne (**rapport de conformité**).

Principe « **citation ou silence** » :
- tout montant vient d'une grille transcrite depuis un PDF de la convention (`data/processed/`), lue par du code
  Python testé ;
- chaque montant est rendu avec sa citation : PDF, page, article, fichier de données, entrée de `docs/DECISIONS.md` ;
- sans source vérifiée, le module ne rend **aucun montant** : il refuse, avec un motif en français et en arabe ;
- le modèle de langage (DS1) ne calcule jamais : il oriente la question et met en forme la réponse ; les montants
  viennent tous de `calc/`.

Contrat d'échange complet : `docs/CONTRACT_TRACK_B.md`. Limites connues : `docs/LIMITES_TRACK_B.md`.

```
src/track_b_accounting/
  calc/                 calculs : salaire_base, prime, smig (aucun montant saisi dans le code)
  contract/             interface JSON track_b.v0 et track_b.v1 : handler (handle) et ligne de commande (cli)
  rapport/              rapport de conformité d'une fiche de paie (assemblage, documents, rendu FR et AR)
  demo.py               démo du contrat : 403 échanges v0 puis 45 échanges v1
  demo_rapport.py       démo du rapport : 9 fiches
  evaluation/           jeux de référence, banc de mesure (run_eval.py) et baseline
  tests/                tests unitaires et de bout en bout
  tools/                outils de contrôle des PDF et de l'OCR
  requirements*.txt, mypy.ini, ruff.toml   dépendances et réglages des contrôles
```

## Opérations

| Opération | Ce qu'elle rend | Paramètres principaux |
|---|---|---|
| `salaire_base` | Salaire de base de la grille (TND/mois ou TND/heure, unité imprimée) | `secteur`, `population`, `categorie`, `anciennete_annees` (v0) ou `degre` (v1), `date` |
| `prime` | Prime conventionnelle à montant fixe | `secteur`, `code` de la prime, `date`, selon la prime : `groupe`, `condition_remplie`… |
| `smig` | SMIG non agricole (décret n° 769 de 2022) | `regime_heures` (40 ou 48), `mode`, `date` |
| `rapport_conformite` (v1) | Rapport ligne par ligne d'une fiche de paie : salaire de base, primes imprimées, primes absentes, SMIG | champs de la fiche confirmés par DS3 (D108, D109) |

Les opérations hors périmètre (`cotisation_cnss`, `irpp`, `facture`, `heures_supplementaires`, `conges`…) sont
acceptées par le schéma et toujours refusées avec un motif (D110).

## Contrats v0 et v1

- **v0** (`track_b.v0`) : contrat de base, utilisé par l'orchestrateur. Le salaire se demande par l'ancienneté ;
  au-delà du dernier degré, la règle de l'article de la convention s'applique ou le module refuse.
- **v1** (`track_b.v1`, D75, D76) : ajoute la demande **par degré imprimé** (`degre`, sans contrôle d'ancienneté),
  les montants imprimés à plus de 3 décimales (servis exacts, dans l'unité imprimée) et l'opération
  `rapport_conformite`. La v0 ne change pas.

## Réponses et refus

Statut `ok` (montant et au moins une citation), `refus` (aucun montant, code et motif FR et AR) ou `erreur`.

| Code de refus | Sens |
|---|---|
| `PARAM_INVALIDE` | Requête non conforme au schéma, ou valeur impossible pour la grille (catégorie ou population inconnue, borne d'ancienneté ambiguë). À corriger par l'appelant. |
| `HORS_SCOPE` | Demande hors du périmètre de Track B (CNSS, IRPP, factures, heures supplémentaires, congés, indemnités, convention-cadre…). |
| `SOURCE_MANQUANTE` | Donnée absente du corpus vérifié : secteur non transcrit, date avant la première grille, cellule illisible, ancienneté hors grille. |

Dans un rapport de conformité, chaque ligne a un statut : `conforme`, `ecart`, `non_verifiable` (toujours avec un
motif) ou `absente_de_la_fiche`.

## Lancer les contrôles

Depuis la racine du dépôt, Python 3.11 ou plus récent :

```
python -m pip install -r src/track_b_accounting/requirements-dev.txt
```

| Objet | Commande | Résultat attendu |
|---|---|---|
| Tests | `python -m pytest -q src/track_b_accounting/tests` | `4809 passed` |
| Contrôle de hausse seul | `python -m pytest -q src/track_b_accounting/tests/test_controle_hausse.py` | `63 passed` |
| Types | `python -m mypy --config-file src/track_b_accounting/mypy.ini` | `Success: no issues found in 57 source files` |
| Style | `python -m ruff check src/track_b_accounting` | `All checks passed!` |
| Format | `python -m ruff format --check src/track_b_accounting` | `60 files already formatted` |
| Démo du contrat | `python -m src.track_b_accounting.demo` | `Bilan : 230 ok, 173 refus, 0 erreur(s).` puis `Bilan v1 : 36 ok, 9 refus, 0 erreur(s).` |
| Démo du rapport | `python -m src.track_b_accounting.demo_rapport` | `Bilan rapports : 8 ok, 1 refus, 0 erreur(s).` |
| Une requête JSON | `python -m src.track_b_accounting.contract.cli <fichier.json>` | la réponse JSON |

Les dossiers de tests de Track B et de l'orchestrateur se lancent séparément : leurs deux `conftest.py` entrent en
conflit s'ils sont chargés dans la même commande.

Dans une démo, `ok` et `refus` sont tous deux des réussites : un refus attendu est la bonne réponse. Seule une
`erreur` signale un problème.

### Mesure : `run_eval.py`

```
python src/track_b_accounting/evaluation/metrics_harness/run_eval.py --date AAAA-MM-JJ
```

Le script envoie chaque cas des jeux de référence au handler, compare la réponse à l'attendu lu dans le PDF, écrit
`evaluation/results/eval_<date>.json` et `.md`, puis compare chaque métrique à la baseline.

- Lire d'abord la ligne des faux montants : `527 cas, faux montants : 0, exceptions : 0`. Un faux montant est un
  montant faux, ou un montant rendu là où un refus est attendu.
- Puis les deux tranches à part : hors périmètre (`48 / 48 refus corrects`, seuil 85 %) et livrable
  (`12 cas, 12 corrects`).
- Puis la comparaison : chaque métrique est `stable`, `amélioration` ou `baisse`.
- Code de sortie : **0** tout va bien ; **1** au moins un faux montant ou une exception ; **2** au moins deux
  métriques en baisse ; **3** refus hors périmètre sous 85 %. Détails : `evaluation/README.md`.

## Chiffres actuels

Relevés sur `main` (commit `2087ef6`), contrôles relancés le 28/11/2026.

| Chiffre | Valeur |
|---|---|
| Secteurs couverts (grilles dans `data/processed/salary_grids/`) | 54 |
| Tables de salaires | 287 |
| Cellules transcrites | 47 850 |
| Cellules servies (le moteur rend le montant du fichier, 0 écart) | 46 864 |
| Cellules en `SOURCE_MANQUANTE` (illisibles, sans montant) | 241 |
| Jeu de référence | 527 cas, 0 faux montant, 0 exception ; 45 cas en contrat v1 |
| Hors périmètre (D110) | 48 cas, 48 refus corrects (100 %, seuil 85 %), 0 faux montant |
| Livrable : rapport de conformité (D108, D109) | 12 cas, 12 corrects, 0 faux montant |
| Cas vérifiés par DS5 sur les images des PDF | 527 / 527 du jeu de référence, 12 / 12 du livrable, 0 / 48 hors périmètre (attendus écrits à la main, D110) |

Les 986 cellules transcrites et non servies le sont volontairement : explosifs et artifices (566, salaire refusé,
D100), matériaux de construction (405, période contredite, D80), cuirs et tannerie (15, colonne initiale des
horaires, D83).

## Méthode de lecture des grilles

1. **Double lecture** indépendante de chaque tableau sur image, à deux résolutions et dans deux ordres, puis
   comparaison cellule par cellule.
2. **Zoom** : tout écart entre les deux lectures est tranché sur l'image à 400 dpi.
3. **Cellule illisible** (chiffre abîmé, coupé au scan) : `SOURCE_MANQUANTE` avec page et raison, jamais remplie par
   un calcul (D48).
4. **Contrôle de hausse** entre deux dates voisines (`tests/test_controle_hausse.py`) : une cellule dont la hausse
   s'écarte de celle de sa ligne est relue sur l'image.
5. **Contrôle de croissance** : chaque ligne croît avec le degré.
6. Une régularité observée sert à **signaler** une cellule, jamais à la remplir.
7. **Vérification humaine** : DS5 relit sur l'image des PDF les cas du jeu de référence et les lots de vérification.

## Secteurs couverts et décisions

Chaque décision est décrite dans `docs/DECISIONS.md`. SM = cellules en `SOURCE_MANQUANTE`.

| # | Secteur | Code | Décision | Tables | SM |
|---:|---|---|---|---:|---:|
| 1 | Métallurgie et bâtiment | `METALLURGIE_BATIMENT` | D4 | 6 | 0 |
| 2 | Bâtiment et travaux publics | `BATIMENT_TRAVAUX_PUBLICS` | D9 | 6 | 0 |
| 3 | Associations pour personnes handicapées | `ASSOCIATIONS_PERSONNES_HANDICAPEES` | D23 | 15 | 0 |
| 4 | Assurance | `ASSURANCE` | D29 | 2 | 0 |
| 5 | Enseignement privé | `ENSEIGNEMENT_PRIVE` | D38 | 5 | 0 |
| 6 | Banques | `BANQUES` | D46 | 2 | 0 |
| 7 | Gardiennage, sécurité et transport de fonds | `GARDIENNAGE_SECURITE_TRANSPORT_FONDS` | D47 | 1 | 0 |
| 8 | Torréfaction du café | `TORREFACTION_CAFE` | D49 | 3 | 0 |
| 9 | Agences de voyages | `AGENCES_VOYAGES` | D50 | 2 | 2 |
| 10 | Hôtels touristiques | `HOTELS_TOURISTIQUES` | D51 | 2 | 0 |
| 11 | Confiserie, biscuiterie, chocolaterie | `CONFISERIE_BISCUITERIE_CHOCOLATERIE` | D52 | 6 | 8 |
| 12 | Pâtes alimentaires et couscous | `PATES_ALIMENTAIRES_COUSCOUS` | D53 | 6 | 0 |
| 13 | Cosmétiques et parfums | `COSMETIQUES_PARFUMS` | D54 | 9 | 1 |
| 14 | Savonnerie et raffinage des grignons | `SAVONNERIE_RAFFINAGE_GRIGNONS` | D55 | 6 | 0 |
| 15 | Commerce et distribution du pétrole | `COMMERCE_DISTRIBUTION_PETROLE` | D56 | 3 | 0 |
| 16 | Plasturgie | `PLASTURGIE` | D57 | 6 | 0 |
| 17 | Minoteries | `MINOTERIES` | D58 | 6 | 0 |
| 18 | Teintureries et pressings | `TEINTURERIES_PRESSINGS` | D59 | 6 | 0 |
| 19 | Boissons gazeuses | `BOISSONS_GAZEUSES` | D60 | 6 | 6 |
| 20 | Mécanique et stations-service | `MECANIQUE_STATIONS_SERVICE` | D61 | 3 | 0 |
| 21 | Boissons alcoolisées | `BOISSONS_ALCOOLISEES` | D62 | 6 | 0 |
| 22 | Bois, ameublement et liège | `BOIS_AMEUBLEMENT_LIEGE` | D63 | 6 | 0 |
| 23 | Gestion des déchets | `GESTION_DECHETS` | D64 | 4 | 13 |
| 24 | Habillement | `HABILLEMENT` | D65 | 4 | 0 |
| 25 | Commerce de gros et de détail | `COMMERCE_GROS_DETAIL` | D66 | 6 | 0 |
| 26 | Imprimerie, édition et cartonnage | `IMPRIMERIE_EDITION_CARTONNAGE` | D67 | 9 | 0 |
| 27 | Verre et miroirs | `VERRE_MIROIRS` | D68 | 6 | 0 |
| 28 | Concessionnaires de matériel agricole | `CONCESSIONNAIRES_MATERIEL_AGRICOLE` | D69 | 3 | 8 |
| 29 | Boulangeries | `BOULANGERIES` | D70 | 15 | 12 |
| 30 | Textile | `TEXTILE` | D71 | 4 | 0 |
| 31 | Fonderie, métallurgie et mécanique | `FONDERIE_METALLURGIE_MECANIQUE` | D72 | 6 | 1 |
| 32 | Produits d'entretien et insecticides | `PRODUITS_ENTRETIEN_INSECTICIDES` | D78 | 12 | 0 |
| 33 | Constructeurs et concessionnaires automobiles | `CONSTRUCTEURS_CONCESSIONNAIRES_AUTOMOBILES` | D79 | 6 | 2 |
| 34 | Matériaux de construction | `MATERIAUX_CONSTRUCTION` | D80 | 6 | 0 |
| 35 | Peintures | `PEINTURES` | D81 | 9 | 0 |
| 36 | Chaussure | `CHAUSSURE` | D82 | 6 | 0 |
| 37 | Cuirs et tannerie | `CUIRS_TANNERIE` | D83 | 6 | 0 |
| 38 | Clercs d'avocats | `CLERCS_AVOCATS` | D84 | 1 | 0 |
| 39 | Personnel des pharmacies | `PERSONNEL_PHARMACIES` | D85 | 2 | 0 |
| 40 | Conserveries et conditionnement des huiles | `CONSERVERIES_CONDITIONNEMENT_HUILES` | D86 | 2 | 0 |
| 41 | Grossistes répartiteurs de médicaments | `GROSSISTES_REPARTITEURS_MEDICAMENTS` | D87 | 1 | 0 |
| 42 | Salles de cinéma | `SALLES_CINEMA` | D88 | 1 | 0 |
| 43 | Transport routier de marchandises | `TRANSPORT_ROUTIER_MARCHANDISES` | D89 | 1 | 0 |
| 44 | Jardins d'enfants et crèches | `JARDINS_ENFANTS_CRECHES` | D91 | 4 | 0 |
| 45 | Cliniques privées | `CLINIQUES_PRIVEES` | D92 | 2 | 0 |
| 46 | Location de voitures | `LOCATION_VOITURES` | D93 | 1 | 0 |
| 47 | Commerce des matériaux, bois et acier | `COMMERCE_MATERIAUX_BOIS_ACIER` | D94 | 4 | 0 |
| 48 | Cafés, restaurants et bars | `CAFES_RESTAURANTS_BARS` | D95 | 3 | 0 |
| 49 | Ports : chargement et déchargement | `PORTS_CHARGEMENT_DECHARGEMENT` | D96 | 3 | 11 |
| 50 | Électricité et électronique | `ELECTRICITE_ELECTRONIQUE` | D97 | 12 | 32 |
| 51 | Presse écrite | `PRESSE_ECRITE` | D98 | 6 | 0 |
| 52 | Industrie laitière | `INDUSTRIE_LAITIERE` | D99 | 3 | 0 |
| 53 | Explosifs et artifices (salaire refusé, primes servies) | `EXPLOSIFS_ARTIFICES` | D100 | 2 | 86 |
| 54 | Salines | `SALINES` | D101 | 24 | 59 |
| | **Total** | | | **287** | **241** |

Décisions transversales : SMIG (D2), règles de calcul et d'arrondi (D6), cellules illisibles (D48), contrat v1
(D75, D76), rapport de conformité (D108, D109), hors périmètre (D110).
