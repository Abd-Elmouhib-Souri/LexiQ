# Qualification combinée DS1 / candidat DS4 P0

## Réconciliation après intégration de #81 dans main

Qualification finale : main `29d7fd9` inclut #81, #141, #143 et #145. Le correctif DS4 publié `ad4f837` (`ds4/fix-salary-unit-comparability`) est intégré avec ses tests : unités mensuelles normalisées, citées et à confiance acceptable, montants eux-mêmes admissibles, observations d'unité séparées et protection de leur statut non confirmé dans le port DS1. Aucune conversion ni qualification brut/net n'est ajoutée.

**605 tests ciblés réussis**, aucun échec, en 133,12 s, sur 28 fichiers de tests de consolidation (DS1/DS4 et rapport DS5). Deux tests BIS supplémentaires relancés séparément : réussis. JavaScript : 23 contrôles/scénarios réussis. Les services de confiance et les extractions des tests restent des fixtures explicites ; aucun nouveau Gemini/OCR LIVE ou parcours authentifié de production revendiqué. La campagne globale interrompue n'est pas comptée. Les preuves locales sont conservées dans `output/pr142_final_2026_12_03/` hors Git.

La consolidation reprend main `f834d24`, incluant #81 et #141. Le conflit dans `v1_handler.py` est résolu en cumulant l'exclusion des sources abrogées et celles des sources non citables/pointeurs ; les références candidates historiques restent distinctes des supports admissibles. L'adaptateur conserve tous les motifs cumulés au lieu d'écraser les motifs de non-citabilité lors d'une abrogation.

Suite aux revues Hadil/Oumaima, `observed_amounts_differ` reste `null` tant que `salary_unit` du contrat et `pay_mode` de la fiche ne sont pas tous deux mensuels, cités et à confiance acceptable. Les deux unités sont aussi conservées comme observations indépendantes ; aucun brut/net n'est déduit, aucune contradiction juridique établie. Les réponses originales restent intactes.

Le backend strict exige désormais une politique explicite `conditional_context_required` : le `False` ajouté au test historique est une adaptation à ce contrat **interne** serveur obligatoire, pas une modification du contrat officiel Track A.

Le régime 42 h est accepté dans la requête officielle de rapport DS5 et conserve la grille conventionnelle ; le SMIG 42 h reste non vérifiable (`SOURCE_MANQUANTE`), sans conversion. Le test DS5 `test_rapport_conformite.py` couvrant ce cas est rejoué dans la consolidation. La confirmation métier d'Oumaima reste limitée à cette distinction, sans preuve d'applicabilité juridique de la grille.

Cette branche sert à la qualification et ne constitue pas une proposition de fusion automatique dans main.

## Révisions combinées — qualification initiale 7921cec

- DS4 P0 : c91cb8d9c099a56bbd6a6579da8ffe328cde4b1f.
- Arbre DS4 vérifié : f9af12e80ea45bde64611490b602dca58b4c03e1, identique à la livraison annoncée.
- Base DS4 : main ba80996dddb02d3e61fab2107465a33c0122ea1b.
- DS1 #134 : a138e70 (composition serveur, contexte documentaire et restitution).
- DS1 #137 : bf69b48 (revues incomplètes et routage documentaire).
- Les deux fusions locales sont sans conflit. Aucun fichier src/track_a_legal de la livraison P0 n'a été modifié.
- #81, #140 et #141 ne sont pas ajoutées à cette qualification.

## Vérifications nouvelles

Le test permanent test_p0_document_context_integration.py compose le vrai builder DS4 publié avec DossierServerRuntime et le snapshot DS1. Il vérifie la séparation contrat/fiche, la conservation des originaux et des reçus, et l'absence de promotion automatique des observations en faits confirmés ou en données éligibles au calcul.

Le replay du package Karim emploie les réponses DS3 capturées à l'identique. Aucune réponse originale ni requête historique n'est réécrite. Les salaires de 641.013 TND restent distincts, les observations horaires ne divergent pas et l'échelon absent de la fiche reste null. Les résultats détaillés de cette exécution locale sont conservés hors Git dans output/ds1_ds4_p0_qualification_2026_12_03/qualification.json.

Le replay simule explicitement la session, les confirmations et le backend de rapports. Il ne prouve pas une confirmation humaine réelle ni une exécution S7/S8 par le fournisseur final. Aucun nouvel appel Gemini, OCR, DS2 ou DS5 LIVE n'est effectué par ce replay.

## Raccordements restant à réaliser

- Fournisseur strict multi-documents réel et adaptation des confirmations au pipeline final.
- Middleware, autorisations et services serveur réels, avec le stockage adapté à l'environnement retenu.
- Plans DS2/DS5 indépendants et date de calcul explicite ; aucune déduction de cette date depuis le contrat.
- Projection du contexte documentaire et salarial dans S7/S8 par DS4.
- Recette commune Karim sur une même révision, avec distinction des composants réels et simulés.

legal_sources_used conserve sa sémantique historique. Aucune validation S9 par avocat ni créance salariale n'est revendiquée. Aucun serveur de démonstration n'a été modifié ou redémarré.

## Résultats de cette qualification

- 90 tests ciblés DS1/DS4 réussis en 2,54 s, sans échec : test_dossier_server.py, test_dossier_document_context.py, test_p0_document_context_integration.py, test_v1_ds3_contract_context.py, test_v1_ds3_contract_payroll_context.py et test_fact_comparison.py.
- 8 contrôles JavaScript de restitution, 5 scénarios de lecture groupée et 10 assertions de revue documentaire réussis.
- Replay Karim avec le builder P0 publié : réussi, deux originaux inchangés et échelon absent préservé.
- Le lancement étendu de toutes les suites orchestrator/track_a_legal a été interrompu ; aucun résultat complet n'en est revendiqué. Cette note n'est pas une contre-qualification indépendante des 1 084 tests historiques annoncés pour P0.
- La contre-revue DS4 de #134 sur a138e70, publiée séparément par Ghofrane, confirme aussi le périmètre préparatoire ; elle ne valide pas automatiquement cette combinaison ni une fusion.

## Actualisation après fusion de #134, #137 et #140

Main `51fba0869f1d567f45eb6274df64d0384dcbdf06` contient désormais #134, #137 et #140. La branche de #142 a été synchronisée avec ce main sans conflit. #140 fait donc partie de cette version actualisée ; la liste d'exclusions ci-dessus décrit uniquement la qualification initiale.

Le diff restant vers main contient 70 fichiers : candidat P0 (y compris ses évolutions du backend strict DS1), composants documentaires DS4 et preuves de qualification combinée. Les ports/UI/garde-fous déjà fusionnés via #134/#137 ne sont plus à intégrer une seconde fois.

Validation après synchronisation : 253 tests ciblés DS1/DS4 et secteurs réussis en 6,62 s ; 23 contrôles/scénarios JavaScript réussis. Aucun nouveau test LIVE ni résultat de suite globale complète revendiqué. Les limites d'authentification réelle, de plans DS2/DS5 et de projection multi-documents S7/S8 restent inchangées.
