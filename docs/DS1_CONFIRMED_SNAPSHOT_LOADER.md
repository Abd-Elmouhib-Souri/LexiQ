# Référence serveur indépendante pour le garde-fou DS4 multi-documents

## Port livré

Le callback public est la méthode liée de l'instance serveur utilisée pour les lectures et confirmations :

```python
load_confirmed_snapshot = runtime.load_confirmed_snapshot
reference = load_confirmed_snapshot(session=session, case_id=case_id)
```

Signature : `load_confirmed_snapshot(*, session, case_id) -> dict`. Passer cette méthode au garde-fou DS4 lors de sa publication ; aucune modification unilatérale de la signature du fournisseur DS4 n'est supposée ici.

Le dictionnaire retourné comporte exactement cinq clés : `dossier`, `subject_id`, `documents`, `session_id`, `expires_at`. La forme des documents reste celle du handoff DS1 : référence de pièce, evidence_id, review_id, réponse DS3 originale, empreinte, champs/primes confirmés, expirations et statut de confiance. `documentary_context` n'est pas retourné : DS4 le reconstruit indépendamment avec son builder.

## Sources et vérifications

Aucun snapshot soumis, liste de confirmations ou résultat DS4 n'est accepté en argument. La source est le dossier serveur lu par `demo_dossiers.read`, les références rechargées par `load_cards(session=...)` et les enregistrements de revue de l'instance `DossierReviewWorkflow`.

Le chargeur vérifie la session non expirée/non révoquée et l'autorisation actuelle d'analyser le dossier via les ports existants. Les revues doivent appartenir à l'acteur et à la session originale de préparation. Une revue locale n'est jamais promue en revue authentifiée.

Les contrôles partagés avec le handoff sont réappliqués : liaison des pièces, provenance et schéma DS3, lecture complète, citations propres au document, nom confirmé, champs sélectionnés admissibles au seuil exact 0,90, confirmation du lien et de toutes les primes, identifiants et expirations. Les sélections conservées côté serveur sont relues ; une liste non vide ne suffit pas à constituer une confirmation admissible.

Deux lectures des dossiers/références/revues, entourées des contrôles de session et d'autorisation, doivent reconstruire le même résultat. Un changement pendant la reconstruction est refusé. Les copies retournées n'exposent pas les objets internes à une mutation. Une confirmation modifiée avant la lecture est reflétée par la nouvelle référence, afin que DS4 puisse constater sa différence avec le snapshot soumis.

Le chargeur ne lance ni DS3, ni le builder, ni DS2, DS5 ou le fournisseur de rapports ; il reste utilisable sans fournisseur DS4 configuré. Aucun endpoint HTTP n'est ajouté.

## Limites explicites

Les dossiers/revues restent en mémoire du processus serveur. Le callback doit donc être lié à la même instance que celle ayant réalisé la préparation ; une instance vide refuse le chargement. Ce port ne fournit pas une persistance, une authentification ou une autorisation externe à lui seul. Les callbacks réels verify_session, authorize et load_cards restent à configurer.

La comparaison indépendante DS4, son fournisseur encore local et la projection S7/S8 restent à qualifier après publication du garde-fou. Aucun changement de contrat officiel, login local, confirmation humaine automatique ou conclusion juridique.

## Tests

Tests permanents dans `src/orchestrator/tests/test_confirmed_snapshot_loader.py` : égalité avec les cinq clés du handoff, indépendance vis-à-vis des données soumises, copies isolées, sessions étrangères/expirées/révoquées, retrait d'autorisation, revues manquantes/locales/incomplètes, confirmations invalides, confiance sous le seuil, citations et références étrangères, expirations non finies et changements pendant la reconstruction. Les services de confiance et DS3/rapports sont des fixtures explicites ; aucun nouveau LIVE ni recette authentifiée réelle revendiqués.

Qualification sur main `51fba08` : **859 tests orchestrator réussis en 73,70 s**, aucun échec, dont **36 tests permanents du chargeur**. Sélection ciblée dossier/serveur/contexte/chargeur : 153 tests réussis. ruff sur les deux modules modifiés : aucune erreur. Les tests sont locaux, avec services de confiance et réponses documentaires simulés explicitement.
