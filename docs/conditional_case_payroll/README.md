# Comparaisons salariales conditionnelles — proposition DS1

Cette préparation côté serveur distingue les faits documentaires confirmés des paramètres déclarés ou hypothétiques. Elle ne transmet rien automatiquement à DS4 et n'ajoute aucune route HTTP ni interface utilisateur.

## Frontières et provenance

`CaseIntegrationWorkflow.prepare_payroll_comparisons` utilise la session documentaire autorisée : identité, rôle, carte, document, durée de validité et provenance DS3 live sont revérifiés. Seuls les champs non nuls, cités et de confiance supérieure ou égale à 0,90 peuvent être confirmés. La confirmation reste explicite.

Chaque paramètre de contexte comporte une valeur, un statut (`confirmed`, `hypothesis`, `unknown`), une origine et une référence. Ces annotations sont des déclarations du demandeur ; `confirmed` ne signifie pas validation juridique. Les faits extraits et leurs citations sont conservés séparément.

Les requêtes produites utilisent le contrat officiel `track_b.v1`, opération `rapport_conformite`. Leur exécution est distincte de la préparation. `attach_conditional_responses` contrôle le schéma et la correspondance des identifiants, sans certifier une provenance LIVE des réponses fournies.

## Exemple synthétique dédié à DS4

[Exemple structuré](proposed_bundle.example.json) : bulletin distinct de la fiche 01 DS5, base imprimée 500,000 TND, brut 592,000, CNSS 54,000, régime imprimé 48 h. La date d'entrée de cette fixture sert uniquement au test ; elle ne fixe pas les futures pièces du dossier.

Deux hypothèses indépendantes sont préparées : `admin_tech` et `execution`. Le moteur DS5 local retourne respectivement 641,013 TND/mois et 3,516 TND/heure. La comparaison horaire signale une différence d'unité : aucune conversion en salaire mensuel n'est effectuée. Le régime conventionnel hypothétique de 42 h ne remplace jamais les 48 h imprimées. Le degré imprimé reste distinct du degré calculé à partir de l'ancienneté exacte.

Aucune population n'est choisie automatiquement. Aucun calcul CNSS, rappel de salaire ou créance n'est établi. Les réponses et citations DS5 sont conservées comme comparaisons conditionnelles, avec `legal_conclusion = null`. La date de référence du dossier et la période du bulletin restent distinctes.

## Accord encore nécessaire

### Correction du groupe de transport — revue DS4

Le groupe de transport reste exclusivement dans le contexte conditionnel, y compris lorsqu'une annotation client porte `status=confirmed` ou `origin=carte`. Ces annotations ne prouvent pas une confirmation authentifiée. Aucun canal de provenance indépendante du groupe n'étant raccordé dans ce parcours, aucun groupe déclaré n'est transmis à DS5. Les anciens bundles contenant déjà ce groupe sont refusés plutôt que de réécrire leur résultat.

Pour les deux populations, le vrai moteur DS5 conserve donc `non_verifiable`, `GROUPE_NON_LU`, une différence nulle et la demande d'attestation de classification. Le contexte conserve la déclaration originale et précise `transmitted_to_ds5=false`.

`validate_conditional_ds4_handoff` exige les échanges et le contexte ensemble, avec correspondance des dossiers, scénarios et request_id. `consume_conditional_ds4_handoff` refuse un consommateur ne recevant que les échanges. Cette interface impose leur transmission conjointe ; elle ne prouve pas leur exploitation sémantique par DS4, qui reste à raccorder et à qualifier collectivement. Aucun raccordement automatique n'est activé.

Qualification sur cette branche : **48 tests dédiés réussis** (5,09 s), puis **5 223 tests DS1/DS5 réussis** (30,66 s). PDF synthétique, Gemini simulé, vrai handler DS5 local ; aucun nouvel appel LIVE ni validation juridique. Ces résultats concernent la branche corrigée, pas une nouvelle qualification combinée avec le dernier main.

Le format `ds1.conditional_payroll.v0` est une proposition interne, pas une extension approuvée de DS4. Le schéma officiel `track_a.v1` interdit les propriétés supplémentaires. Aucun résultat DS5 n'est injecté dans ses faits documentaires ou sources juridiques. Le raccordement effectif attend l'accord de Ghofrane et Oumaima sur la frontière du contrat.

Restent à confirmer : secteur et sources DS2 auprès de Mouhib, divergence d'empreinte du PDF, applicabilité des grilles et dates, éventuelles revalorisations du SMIG, contradiction panier 0,160/0,560 et libellé de la prime de déplacement. Les montants imprimés ne sont pas corrigés pour résoudre ces réserves.

## Vérification

La recette du 29 novembre est effectuée après intégration du correctif #85 (`68626d5`) et synchronisation avec main (`34dfd4f`). **5 234 tests réussis** : `python -m pytest -q src/orchestrator/tests src/track_a_legal/tests/test_ds3_v1_document_facts.py src/track_b_accounting/tests` (29,06 s). PDF synthétique natif, Gemini simulé, vrai moteur DS5 local ; aucun appel DS2/DS4 ni validation juridique.

## Corrections de la revue DS4

Chaque ligne de prime doit être codée explicitement ; toute ligne non sélectionnable bloque le rapport, même omise. Une liste partielle ne peut donc pas faire passer une prime imprimée pour absente.

Le nom complet du salarié doit être confirmé, cité et correspondre au sujet de la carte (normalisation Unicode/casse/espaces seulement). Les identifiants DS3 request_id, case_id, card_id et document_id sont vérifiés indépendamment. Le constructeur DS1 transmet case_id uniquement en v2 pour une carte de dossier.

`build_conditional_ds4_handoff` prépare [le format proposé](ds4_handoff.example.json) : `ds5_exchanges` contient les paires officielles complètes, copiées sans modification ; `conditional_payroll_context` reste séparé de Track A v1. Il conserve les identifiants, les paramètres avec leurs statuts et origines, la date de référence, les réserves et les références documentaires. Le contexte ne duplique ni le snapshot DS3, ni ses extraits bruts ; le bundle source reste destiné au stockage backend protégé, pas aux rapports minimisés. Les échanges DS5 eux-mêmes restent complets conformément à la demande DS4.

Les annotations restent `caller_declared` / `pending_verification`, avec `backend_document_association_verified=false`, même si un paramètre est déclaré `confirmed`. La concordance de nom et la session DS1 ne constituent pas une attestation indépendante. DS4 doit effectuer ses propres validations sémantiques et les associations doivent être vérifiées par les fournisseurs backend de confiance avant raccordement automatique.

La PR reste Draft : accord collectif sur le contexte complémentaire et revue de Ghofrane et Oumaima attendus. Aucun envoi automatique vers DS4 n'est activé.

## Réserves salariales après clarification DS5 - 29 novembre 2026

La branche est resynchronisée avec main `5fb669f`. Les textes des primes corrigés par Oumaima sont lus depuis les données DS5 existantes : aucun calcul, barème ou montant n'est modifié côté DS1.

`attach_conditional_responses` conserve intégralement les réponses officielles, leurs hypothèses FR/AR, citations, observations, montants, unités et statuts. DS1 ajoute séparément des `report_reservations` de provenance `ds1_server_policy`, statut `pending_verification`, dans les scénarios du contexte conditionnel :

- `GRID_APPLICABILITY_UNVERIFIED` lorsqu'un montant de salaire de base est retourné : la disponibilité d'une grille ne certifie pas son applicabilité à la date demandée. La formulation ne prétend pas connaître une nouvelle grille ni une date d'effet absente de la réponse.
- `SMIG_SUBSEQUENT_REVALUATIONS_UNVERIFIED` lorsqu'un montant SMIG est retourné : le référentiel du projet est celui de 2022 ; les revalorisations postérieures ne sont pas vérifiées par Track B.

Ces réserves s'appuient sur `docs/LIMITES_TRACK_B.md`, sections 8 et 9 (D2/D6). Elles expriment une prudence du serveur, pas une nouvelle preuve juridique. Elles sont recalculées lors du transfert plutôt que reprises d'une annotation client. Le contrat officiel Track A v1 reste inchangé.

`build_conditional_report_presentation` fournit une restitution complémentaire FR/AR : réserves DS1 puis texte officiel DS5 intégral, sans le réécrire. Les exemples `conditional_presentation.example.fr.txt` et `.ar.txt` illustrent les deux hypothèses synthétiques. Cette fonction est préparée pour le raccordement ; aucune nouvelle route UI ni transmission automatique DS4 n'est activée.

Les tests aval utilisent le vrai handler DS5 pour la contradiction panier 0,560/0,160 et ses dates inconnues, les conditions corrigées de déplacement « 40 km au plus », et la séparation degré imprimé 2 / degré déduit 4. Ils ne représentent pas une nouvelle extraction DS3 des primes de panier/déplacement. Les conditions d'octroi non vérifiées restent non vérifiables ; aucune `condition_remplie` n'est ajoutée au contrat. Les deux populations restent séparées, sans conversion, calcul CNSS ni créance.

Qualification après mise à jour : **5 242 tests réussis, aucun échec**, en 69,48 s : `python -m pytest -q src/orchestrator/tests src/track_a_legal/tests/test_ds3_v1_document_facts.py src/track_b_accounting/tests --tb=short`. Une relance de diagnostic redondante a été interrompue après réception du résultat complet ; elle n’est pas comptée comme qualification supplémentaire.
