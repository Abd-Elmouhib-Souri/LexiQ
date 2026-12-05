# Recette DS1 après étape C — 29 novembre 2026

Recette actualisée après la fusion #107 : main `5fb669f`, intégré sans conflit dans la branche de recette au commit `9494553`. Référence historique avant D30 : `2584024`. Contrat officiel enrichi DS2 #104 inclus.

## Résultats observés

- Registre d’archive : 56 entrées ; corpus servi : 3 743 documents et 57 sources.
- **D30 livré : 54 secteurs actifs**, avec liens DS5 et preuves de source. Le vocabulaire juridique D21 reste à **7 entrées** dans la révision examinée : ce constat ne doit plus être interprété comme une couverture DS1 paie limitée à 7 secteurs. D30 alimente directement le parseur paie. Les deux conventions-cadres ne sont pas des grilles salariales actives.
- Détection sur les libellés complets : **54/54 FR et 54/54 AR**, contre **9/54 FR et 7/54 AR** avant #107, avec le même protocole. Les deux reconnaissances françaises supplémentaires avant D30 sont les libellés paie textile et boulangeries traités dans DS1. Détails reproductibles : [avant](routes_before_d30.json) et [après](routes_after_d30.json).
- « construction métallique » sélectionne `construction_metallique` côté DS2 et `METALLURGIE_BATIMENT` via D30 côté DS5. « métallurgie » seule reste ambiguë.
- Deux appels au vrai handler DS2 avec le corpus versionné ont retourné `mode=live`, `status=ok`, conformes au schéma officiel enrichi, sans extension temporaire : articles 23 et 26, page 11, `doc_kind=article`, `citable=true`, origine de date `avenant:7`, date déclarée `2002-07-01`.
- Les références de la convention-cadre transversale sont également retournées avec `sector=null` : pages 7 et 8. Elles ne constituent pas une contamination par un autre secteur.

La date de requête `2026-03-01` est celle du scénario synthétique. Les métadonnées retournées, leur statut et leur indicateur d’applicabilité ne constituent pas une validation juridique indépendante en mars 2026. Aucun contrôle visuel des pages PDF n’est revendiqué ici.

## Empreintes et artefacts

Les 71 documents construction métallique portent la même empreinte déclarée `source_digest_sha256` : `24ab7c0dc5ed363fd5e99bce9fed5c805c0bfadd9aeee44e8a004237665fb4fd`. Selon la clarification de Mouhib, elle désigne le **condensé JSON d’entrée**, pas le PDF. Cette recette relève la valeur du corpus ; elle ne recalcule pas l’empreinte du condensé original absent de cette recette.

L’empreinte PDF communiquée par Ghofrane porte sur un autre artefact. Aucun lien d’intégrité PDF n’est déduit de leur comparaison. La recherche ciblée dans DS1 ne révèle pas d’utilisation de `source_digest_sha256` comme empreinte PDF : aucune correction fonctionnelle de ce type n’était nécessaire.

## Reproduction et conservation

Depuis la racine du dépôt :

```powershell
python -X utf8 scripts/validate_ds1_post_stage_c.py
```

Le script exige le corpus local versionné, refuse un fallback mock, vérifie les réponses officielles et les sources citables. Il n’utilise ni fixture DS2 ni extension du schéma. Les requêtes et réponses complètes sont conservées dans `tmp/post_stage_c_2026_11_29/`, hors Git ; le manifeste publié conserve leurs empreintes et des métadonnées minimisées. Le script ne modifie ni le corpus ni D21/D30 et n’établit aucune conclusion juridique. Le mode LIVE décrit ici le handler Python et son corpus local, pas un déploiement distant ni un parcours E2E DS3–DS4–DS5.

La reproduction dépend des versions du code et des fichiers hachés dans le manifeste. Les réponses historiques sauvegardées ne sont pas présentées comme une nouvelle extraction documentaire DS3.

## Validation et suites par responsabilité

**181 tests réussis, aucun échec** : 72 tests précédents, 108 cas de détection des libellés D30 (54 FR + 54 AR) et un contrôle de classification des conventions-cadres.

```powershell
python -X utf8 -m pytest -q src/orchestrator/tests/test_sector_migration.py src/orchestrator/tests/test_legal_retrieval_adapter.py src/legal_retrieval/tests/test_legal_pointeur_non_cite.py src/legal_retrieval/tests/test_legal_get_article_citables.py src/orchestrator/tests/test_d30_sector_delivery.py
```

- Mouhib : enrichir le vocabulaire D21 et les alias manquants. D30 est désormais livré ; ne plus le signaler comme manquant. Confirmer le relevé D90 des cinq documents marqués `abroge` et l’interprétation de l’écart 42 h/48 h. Le comptage observé est 57 `en_vigueur`, 5 `abroge`, 9 `inconnu` ; il ne remplace pas ce relevé.
- Oumaima : D30 à 54 secteurs actifs livré via #107. Cette recette utilise sa table sans inventer de correspondance supplémentaire.
- DS1 : couverture des 54 libellés complets rejouée ; traiter séparément les cinq blocages d’intention identifiés ci-dessous. Ne pas confondre 56 conventions enregistrées avec 56 secteurs routables. `cadre` (CC-CADRE) et `cadre_agricole` (CC-CADRE-AGRICOLE) sont les deux conventions-cadres sans grille : ils ne sont pas des secteurs routables pour un calcul DS5. Cela ne supprime pas leur rôle de sources juridiques DS2. SMIG-GRILLE n’a pas de code sectoriel.
- Ghofrane : qualifier les nouvelles réponses et leur applicabilité ; la validation humaine et le contrôle PDF restent distincts.

Le contrat enrichi est désormais publié dans le main examiné. L’alignement DS4 #81, ses tests sans extension temporaire et sa revue finale demeurent un travail séparé ; cette recette ne l’active ni ne l’approuve.

## Protocole exact : détection distincte de l'exécution complète

`measure_ds1_sector_routes.py` construit 108 questions à partir des libellés complets FR/AR de D30. Chaque question contient une catégorie, une ancienneté et une date explicites ; aucun code sectoriel attendu n'est injecté dans la requête. La catégorie de test n'est pas présumée valide dans chaque grille.

Le script passe par `chat`, la machine d'états et le dispatcher réel vers Track B local. Il mesure séparément le code extrait par le parseur paie et le code effectivement envoyé au spécialiste. L'identité et la carte restent celles de la démonstration, sans revendication d'authentification de production.

| Indicateur | Avant #107 (2584024) | Après #107 (main 5fb669f) |
| --- | --- | --- |
| Secteur extrait FR | 9/54 | 54/54 |
| Secteur extrait AR | 7/54 | 54/54 |
| Appel DS5 avec le bon secteur FR | 9/54 | 52/54 |
| Appel DS5 avec le bon secteur AR | 7/54 | 51/54 |

Les cinq écarts après extraction sont des problèmes d'intention, pas de D30 :

- FR : « Fabrication de chaussures et articles similaires » et « Explosifs et articles pyrotechniques » passent en clarification (le mot « articles » interfère avec l'intention juridique).
- AR : les libellés complets imprimerie, plastique et verre/miroir contenant « تحويل » aboutissent au refus du filtre de conversion.

Aucun correctif fonctionnel de ces cinq cas n'est introduit par cette contribution de recette. Le résultat 54/54 est une mesure de détection sectorielle ; il ne doit pas être présenté comme 54 calculs réussis ou 54 parcours de chat aboutis.

Les formes courtes non publiées restent non reconnues : `minoterie`, `clinique`, `صنع الأحذية`, `bois` et `المعادن` provoquent une clarification dans le protocole testé. La forme générique « métaux » reste volontairement ambiguë ; tous les termes courts ne doivent donc pas devenir des alias automatiques. Les listes avant/après incluent ces observations, sans les ajouter à D21 ni D30.

Reproduction sur la révision actuelle :

```powershell
python -X utf8 scripts/measure_ds1_sector_routes.py --output tmp/routes_after_d30.json
```

Pour l'avant/après : lancer le même script depuis un worktree à `2584024`, avec `--catalog` pointant vers le D30 actuel. Le script importe DS1 depuis le répertoire de travail ; seul le catalogue d'évaluation est partagé. Cela reproduit la reconnaissance historique sans remplacer les données du worktree ancien.

## Précision de la revue Oumaima : 47 correspondances, pas 49

Dans le constat historique avant #107, les **49 codes absents de D30 se décomposaient en 47 correspondances inscriptibles et deux conventions-cadres sans grille** :

- `CC-CADRE` / `cadre` ;
- `CC-CADRE-AGRICOLE` / `cadre_agricole`.

Ces deux codes ne doivent pas être ajoutés à D30 comme secteurs actifs de calcul. Référence : [D74, paragraphe « Mise à jour » dans DECISIONS.md](../DECISIONS.md), précisé dans la [PR #105](https://github.com/SouissiOumaima/9anoun-AI/pull/105). D30 #107 inscrit désormais les 47 correspondances en plus des sept existantes, soit 54 ; aucune correspondance inscriptible ne manque dans la révision actuelle.

Le manifeste sépare maintenant `missing_d30_codes` (uniquement les correspondances inscriptibles encore absentes, liste vide après #107), `framework_codes_without_salary_grid` (`cadre`, `cadre_agricole`) et `d30_eligible_sector_count` (54). La liste des codes absents du vocabulaire D21 reste un inventaire juridique distinct ; elle n'est pas une liste de grilles DS5 à ajouter.

Oumaima a confirmé indépendamment que le rejeu sur main `a5e7317` donne le même résultat historique que `2584024`, empreintes des réponses DS2 comprises. Notre vérification Git confirme que seul `docs/DECISIONS.md` change entre ces deux révisions. Cette attestation de revue n'est pas présentée comme une nouvelle exécution sur `a5e7317` réalisée par DS1. Le rejeu courant après #107 a également conservé les empreintes des deux requêtes/réponses DS2 lors de la clarification du manifeste.
