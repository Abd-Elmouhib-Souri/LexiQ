# Consolidation DS4 vers main — 30 novembre 2026

Cette livraison rapproche la branche `ds4/track-b-compliance-integration`
(`9969697`) de `main` (`3fc5e15`). Les PR #100, #102 et #112 ont été intégrées
dans la branche DS4 ; leur présence dans cette branche ne signifiait pas leur
présence dans main.

## Résolution des conflits DS1

Les trois zones conflictuelles de `src/orchestrator/case_integration.py` sont
réconciliées en conservant les deux parcours :

- `register_strict_execution` et la liaison à la session de préparation de #100 ;
- `prepare_payroll_comparisons` de #89, déjà dans main, avec ses échanges
  documentaires originaux et son contexte conditionnel séparé ;
- le contrôle des identifiants DS3 `request_id`, `case_id`, `card_id` et
  `document_id` ;
- une seule copie de `raw_ds3` et `evidence_id` dans la session serveur.

Le parcours historique `complete` reste distinct du parcours strict. Aucune
annotation déclarative n'est promue en confirmation authentifiée par la
résolution de conflit.

## Périmètre de revue

Le diff comprend aussi la livraison DS4 documentaire, les contrôles de confiance
et les rapports S7/S8 déjà présents dans la branche collective. Ce n'est pas
une simple correction de trois lignes. Les schémas officiels ne sont pas
modifiés par la résolution de conflit.

Cette consolidation ne prétend pas intégrer les révisions locales DS4
`ff8ca1a` et `c119b1a`, ni qualifier à elle seule leur combinaison V9/D43/V7.
Elle ne raccorde pas automatiquement l'espace dossier de #114 au backend DS4.
Le stockage mémoire, l'authentification injectée dans les tests et la validation
juridique humaine restent des limites distinctes.

Les résultats historiques de qualification conservent leurs révisions d'origine.
Une revue de cette version consolidée est nécessaire avant toute fusion dans
main ; aucune fusion automatique n'est activée.

## Vérification de la version consolidée

Commande exécutée après résolution des trois zones conflictuelles :

```powershell
python -X utf8 -m pytest -q src/orchestrator/tests src/track_a_legal/tests --tb=short
```

Résultat : **2 653 tests réussis, aucun échec**, en **1 644,48 secondes**
(27 min 24 s). Aucun test n'a été modifié pour obtenir ce résultat.
La compilation de `case_integration.py`, l'absence d'entrées conflictuelles dans
l'index et le contrôle du diff par rapport à main ont également été vérifiés.
Cette exécution couvre les suites DS1 et DS4, pas toute la suite du dépôt et
pas une nouvelle extraction Gemini/OCR LIVE.
