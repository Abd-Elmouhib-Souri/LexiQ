# DS4 - Qualification D43/V9

Date de qualification : 2026-11-29

## 1. Perimetre

Qualification locale du parcours documentaire, comptable
et juridique conditionnel pour le regime de 42 heures.

- Branche : `ds4/d43-v9-combined-validation`
- Commit de base : `9a6648569db55724a4c55c69c77853e5159bdd60`
- Arbre Git de base : `87efd9b3897c820edd996cb18e2133420e4d10ef`
- V9 source : `3761ee489b6a2d41dc68a013d6843d236080ecff`
- D43 source : `2b2d064ecd64d833249668e50fb9678936ca9962`
- Nouveau test non encore commite : `src/orchestrator/tests/test_d43_secure_handoff_e2e.py`
- SHA-256 du nouveau test : `d2eee263a3f802e906fbbc3646e9277fe24ca98882de99fd524a216a07543ff4`

## 2. Qualification consolidee

- Suites executees : 14
- Tests reussis : 439
- Echecs : 0
- Duree : 445.22 secondes
- Regression detectee : aucune dans le perimetre teste

Les resultats des campagnes anterieures ne sont pas
additionnes au total consolide.

## 3. Provenance documentaire

- Document fictif : DS3-01
- PDF original : paie_fictive_01_fr.pdf
- Regime documentaire : 42 heures
- Citation du regime : p1_l7
- Salaire de base : 641.013 TND
- Citation du salaire de base : p1_l8
- Salaire brut : 733.013 TND
- Cotisation CNSS : 67.291 TND

Les identifiants de dossier, carte, requete et document
sont produits par le parcours DS1/DS3.
Aucune modification de la reponse DS3 originale.

## 4. Hypotheses professionnelles DS5

| Hypothese | Reference | Statut salaire de base |
|---|---|---|
| admin_tech | 641.013 TND/mois | conforme |
| execution | 3.516 TND/h | non_verifiable |

- Deux echanges DS5 independants et preserves.
- Prime de transport : 56.000 TND.
- Prime de presence : 36.000 TND.
- Classification des primes explicite dans le scenario.
- Groupe de transport non etabli.
- SMIG : non_verifiable, sans montant de reference.
- Aucune conversion horaire/mensuelle automatique.
- Reserve GRID_APPLICABILITY_UNVERIFIED preservee.

La conformite comptable conditionnelle ne constitue pas
une conclusion juridique ni une preuve d'applicabilite
de la grille salariale.

## 5. Integration PREPARED et LIVE

Les deux modes sont qualifies jusqu'aux livrables S7/S8.

- Couverture documentaire validee.
- Prevalidation metier validee.
- Contextes DS3, DS5 et conditionnel coherents entre S7/S8.
- PREPARED : aucun appel DS2.
- LIVE : un appel au moteur DS2, statut ok.
- Trois citations DS2 retournees.
- Idempotence validee.
- Snapshot serveur preserve.
- Pipeline : preparatory.
- Scope LIVE : configured_ds2_retrieval.

Le champ ds2_live_execution_performed conserve sa
semantique officielle pour le fournisseur configure.

## 6. Securite

Neuf scenarios negatifs verifies dans les deux modes :

1. Session etrangere.
2. Utilisateur etranger.
3. Organisation etrangere.
4. Role different.
5. Session expiree.
6. Snapshot expire.
7. Snapshot revoque.
8. Autorisation refusee.
9. Dossier non autorise.

Resultats : neuf tests reussis, dix-huit verifications
de refus, aucun appel DS2 non autorise et aucune
mutation du snapshot original.

## 7. Garanties et limites

- Aucune conclusion juridique automatique.
- Aucune creance salariale automatique.
- Aucune authentification officielle du document.
- Aucune validation automatique par un avocat.
- Contrats officiels preserves.
- Scenarios historiques V9 preserves.

La qualification utilise les moteurs DS3, DS5, DS2
et DS4 dans un environnement local.

Le client Gemini, les controles externes d'authentification
et la confirmation humaine sont simules.
Le plan serveur repose sur des fixtures de qualification.
Le stockage utilise MemoryExecutionStore.

La persistance reelle, le middleware d'authentification,
les autorisations de production et la validation humaine
restent hors du perimetre de cette qualification.

## 8. Conclusion

D43/V9 : QUALIFICATION TECHNIQUE LOCALE VALIDEE.

Livraison et integration collective soumises a revue.
Ce rapport ne constitue pas une validation de production
ni une certification juridique.
