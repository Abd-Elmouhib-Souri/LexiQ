# Raccordement DS1 des fournisseurs stricts DS4 — 29 novembre 2026

## Levée de la réserve technique DS4

Ghofrane rapporte une revue indépendante de `ffd84b0` et `f116a2e`, avec 69 tests de `test_strict_ds4_backend.py` réussis, aucun échec. Elle lève sa réserve sur la liaison à la session initiale, le contrôle dans le handoff et la protection de l'expiration. Cet avis favorable porte sur ce périmètre ; les anciennes mentions de revue DS4 attendue ci-dessous sont historiques.

Le retour est reçu par email. Lors de la vérification GitHub, #100 reste Draft et la revue formelle Oumaima `CHANGES_REQUESTED` sur l'ancienne révision reste ouverte. La fusion n'est pas présentée comme acquise ; une actualisation des revues est demandée sans les contourner. La combinaison isolée de `902407b` avec la branche DS4 `23fd50c` se fait sans conflit et `git diff --check` passe.

Nouvelle qualification de cette combinaison : **97 tests réussis, aucun échec**, en 68,57 s, commande `python -X utf8 -m pytest -q src/orchestrator/tests/test_strict_ds4_backend.py src/orchestrator/tests/test_case_integration.py --tb=short`. DS2/DS3 simulés dans les fixtures ; aucune nouvelle extraction LIVE ni suite globale revendiquée.

Middleware réel, stockage persistant et qualification E2E authentifiée en production restent des étapes distinctes de cette levée de réserve.

## Actualisation de coordination après le retour DS4 `b79e709`

Ghofrane confirme par email la qualification technique de la réponse existante `REQ-DS3-ABS-001` : contrats et identifiants vérifiés, trois faits monétaires convertis avec citations, rapports S7/S8 produits et originaux conservés. Cette réponse n'est donc plus à demander pour cette qualification. Aucune nouvelle extraction DS3 n'est nécessaire à ce titre. Ce constat est une qualification rapportée par DS4, pas une nouvelle exécution indépendante DS1 ni une confirmation humaine automatique.

Dans son environnement dédié, Ghofrane rapporte une seule distribution `opencv-contrib-python==4.10.0.84`, OpenCV 4.10.0, PaddlePaddle 3.3.1, PaddleOCR 3.7.0, `pip check` sans conflit et 414 tests DS3 réussis, un ignoré et un avertissement (95,93 s), dont le véritable moteur PaddleOCR. La restriction Windows du test de sécurité et la réussite Linux rapportée par Hadil restent deux observations distinctes. Ces résultats ne constituent pas une nouvelle qualification de notre environnement ni une preuve de fusion de #98.

`ds4_ds3_review_verification.v1` reste un contrôle backend de confiance : aucun champ de confirmation ne doit être ajouté artificiellement à la réponse DS3. La correction DS1 de liaison à la session initiale est publiée dans `ffd84b0` ; sa nouvelle revue par Ghofrane reste attendue. Le raccordement au middleware réel, aux autorisations et aux stockages persistants, puis la recette E2E conjointe, restent à qualifier. La réception et la qualification documentaire DS3 ne ferment pas ces points.

Les cinq documents DS4 sont annoncés actualisés au commit `b79e709`. Le présent ajout enregistre ce retour sans importer ces fichiers ni modifier les contrats, les dépendances OCR ou les données DS3. La validation juridique humaine reste distincte et aucune conclusion juridique n'est revendiquée.

## Livraison

Contribution vers la branche DS4 `ds4/track-b-compliance-integration`, examinée à `9785232` (implémentation E2E `1cfa343`). Elle ne fusionne pas automatiquement la livraison DS4 dans main et ne modifie aucun contrat JSON partagé.

`TrustedDS4Backend` raccorde les fournisseurs de couverture, de vérification des revues, de corrélation salariale, d'autorisation DS2 et de recherche DS2 à des références sauvegardées côté serveur. Son entrée `run(live=...)` charge ses sources par identifiants ; elle ne reçoit pas de manifeste ou de collection de sources depuis le client.

Le parcours historique DS1 reste disponible. Le nouveau parcours strict est explicitement configuré côté serveur et n'est pas automatiquement activé dans l'application de démonstration.

## Correction réellement nécessaire côté DS1

La construction de la requête DS3 v2 omettait `case_id`, même depuis une Case Card. Le service conservait donc `case_id=null`, incompatible avec les contrôles stricts DS4. DS1 transmet maintenant l'identifiant de la Case Card autorisée et vérifie son retour. Aucun identifiant n'est ajouté après coup à la réponse DS3. Les requêtes v1 et les cartes société/client gardent leur comportement.

## Origine indépendante des références

- `authenticate()` est une dépendance du middleware serveur : elle retourne une `AuthenticatedSession` contenant l'identité, l'identifiant de session et son expiration. L'identité fictive de la démo n'est pas automatiquement authentifiée.
- `authorize(actor, case_id, request_id)` doit vérifier l'accès actuel au dossier et l'actualité du plan, y compris les pièces associées. Seul le booléen exact `True` est accepté. Une révision de carte modifiée doit invalider son autorisation.
- `MemoryExecutionStore` conserve une copie des originaux autorisés. Les lectures retournent des copies ; un même identifiant ne peut pas être écrasé. Le stockage local est borné à 32 exécutions par défaut, non persistant ; son remplacement et son cycle de purge restent du ressort du backend déployé.
- Le manifeste de couverture vient du plan serveur, pas des listes soumises à DS4. Une pièce ou un échange attendu manquant entraîne un refus ; le manifeste n'est pas réduit automatiquement.
- La vérification de revue reconstruit l'empreinte à partir de la réponse DS3 originale, des faits reconvertis et de la sélection sauvegardée. Elle n'approuve pas une empreinte simplement présentée par l'appelant. Ce raccordement local accepte les revues de l'acteur et de la session courante uniquement.
- La corrélation salariale est reconstruite depuis les échanges DS5 stockés et les associations du plan. Les modes simulation indépendante et liaison documentaire restent distincts.
- L'autorisation DS2 compare les empreintes des requêtes complètes sauvegardées. Le fournisseur reçoit des identifiants seuls. La recherche est autorisée avant exécution, sans requête de repli implicite.

À chaque accès : organisation, utilisateur, rôle, session, accès au dossier, expiration et révocation sont contrôlés. Une modification du snapshot pendant son utilisation est refusée. Les confirmations sont vérifiées sans mutation ; une nouvelle tentative après succès sur la même instance d'exécution retourne une copie du résultat, sans relancer DS2. Une révocation invalide aussi la restitution d'un résultat en cache. L'idempotence entre plusieurs processus ou instances doit être portée par le stockage backend déployé.

## Branchement sur une revue liée à la session middleware

`CaseIntegrationWorkflow.prepare(..., authenticated_session=current_server_session)` lie la revue à la session middleware dès la préparation. Cette valeur est fournie exclusivement par le coordinateur serveur, jamais par le formulaire ou la réponse DS3.

`CaseIntegrationWorkflow.register_strict_execution` réutilise ensuite les originaux privés de cette préparation liée, après confirmation explicite d'une sélection admissible et du lien à la pièce. Elle vérifie de nouveau la carte autorisée et la session avant de créer le snapshot serveur. Ni les valeurs, ni les citations, ni les confirmations ne sont reconstruites depuis un formulaire client.

Le coordinateur serveur fournit :

```python
preparation_session = current_authenticated_session()
review = workflow.prepare(
    actor=preparation_session.actor,
    authenticated_session=preparation_session,
    context=authorized_context,
    repository=authorized_card_repository,
    subject_id=subject_id,
    evidence_id=evidence_id,
    legal_request=authorized_legal_request,
    language="fr",
)

# Au moment de la confirmation, le middleware fournit à nouveau sa session.
current_server_session = current_authenticated_session()
registration = workflow.register_strict_execution(
    authenticated_session=current_server_session,
    context=authorized_context,
    repository=authorized_card_repository,
    review_id=review["review_id"],
    confirmed_fact_ids=explicit_selection,
    confirm_document_link=True,
    load_plan=case_plan_store.load,
    load_salary_exchange=salary_exchange_store.load,
    execution_store=execution_store,
)

backend = TrustedDS4Backend(
    case_id=registration['case_id'],
    request_id=registration['request_id'],
    authenticate=current_authenticated_session,
    authorize=case_policy.check_current_execution,
    load_record=execution_store.load,
)
result = backend.run(live=True)
```

Les symboles de middleware, politique, plan et stockage salarial ci-dessus sont les dépendances de l'application à fournir, pas des fonctions existantes implicitement activées. Les fournisseurs ne doivent jamais être sélectionnés depuis une requête HTTP ou un prompt.

`load_plan` reçoit `organization_id`, `case_id`, `request_id`. Il renvoie exactement `expected_ds3_document_ids`, `expected_ds5_request_ids` et `correlation_manifest`, établis avant l'exécution. `load_salary_exchange` reçoit l'organisation, le dossier et l'identifiant DS5 ; il renvoie la paire officielle `request`/`response` conservée par DS1, avec `case_id`.

La passerelle actuelle exporte l'unique document de la session DS1. Un plan exigeant davantage de documents est refusé ; le backend strict peut lire un snapshot multidocument issu d'un collecteur serveur distinct. Aucun endpoint HTTP nouveau ni nouveau mécanisme d'authentification de production n'est livré ici. Le serveur appelant doit convertir les exceptions en messages contrôlés et ne pas exposer les sources ou traces techniques.

## Compatibilité avec les autres livraisons

- #47 est déjà fusionnée ; sa livraison n'est pas à refaire. La checklist DS4 est corrigée.
- #67 est fusionnée ; les heures avec unité sont normalisées par DS3, sans normalisation inventée côté DS1.
- #85, fusionnée, produit le rapport DS5. Son stockage serveur doit conserver la paire officielle intégrale pour ce raccordement, pas seulement le texte affiché au navigateur.
- #89 reste une proposition de comparaisons conditionnelles indépendante. Son format interne n'est pas injecté dans `track_a.v1` ni converti automatiquement en échange officiel DS5.
- #81/#90 et l'extension officielle DS2 restent distinctes. Aucune extension temporaire de schéma ni suppression de validation n'est utilisée pour activer le parcours.
- La politique monétaire TND et l'applicabilité salariale restent à confirmer collectivement. Une confirmation utilisateur ou une empreinte technique ne certifie ni authenticité officielle, ni applicabilité, ni créance salariale.

## Recette et limites

Les tests exercent les fournisseurs DS1 réels avec le moteur DS4 et S7/S8 locaux. Une recette part d'une vraie session DS1 `prepare`, d'une lecture PDF locale avec Gemini simulé et d'un rapport produit par le véritable handler DS5. Les recherches DS2 des tests restent injectées ; aucun appel DS2 LIVE nouveau n'est revendiqué.

Les **69 tests ciblés** des fournisseurs et du parcours de dossier passent (123,07 s).

Une recette préparée historique, antérieure au correctif d’expiration Unix `8e7b77a`, utilise le scan fictif fourni par Wiem, son résultat PaddleOCR déjà en cache et un **nouvel appel Gemini réel** : trois faits monétaires confirmés, un échange DS5 réel local et le moteur strict DS4 produisent S7/S8. Aucun appel DS2 n'est effectué. La session et la confirmation sont scriptées pour le test, sans revendication d'authentification de production. La population admin_tech et le secteur DS5 servent à une simulation indépendante, pas à une profession ou une applicabilité juridique confirmée. [Preuves et empreintes](strict_backend_recette_2026_11_29/summary.json).

Le résultat conserve `legal_conclusion=null`, `lawyer_validated=false`, les sources et les hypothèses. Les tests négatifs couvrent notamment : absence d'authentification, compte/organisation/rôle/session étrangers, accès révoqué, expiration, rejeu, sélection forgée, pièces ou échanges manquants et requête DS2 modifiée.

Les sessions de revue de `CaseIntegrationWorkflow` (`_sessions`), dont dépend `register_strict_execution`, sont également limitées à la mémoire du processus : elles ne survivent pas à son arrêt et ne constituent pas un registre persistant de confirmations authentifiées. Une revue perdue doit être renouvelée ; aucun transfert silencieux de session entre processus n’est livré.

Avant qualification LIVE réelle : approuver les contrats internes avec Ghofrane, raccorder le middleware et les stockages persistants du backend déployé, finaliser corpus/références DS2, confirmer les hypothèses DS5 et effectuer la revue humaine S6/S9. Les résultats automatisés ne remplacent pas ces validations.

## Qualification combinée historique (main 81eac42)

La fusion simulée de la correction DS1 `0db2c69` et de la branche DS4 `9785232` avec main `81eac42` est sans conflit. La suite complète a terminé en une invocation pytest parallèle : **8302 tests réussis, 5 ignorés, aucun échec**, avec 7 avertissements, en 685.72 secondes. Commande : `python -u -m pytest -q src -n 4 --dist loadfile --tb=short -rs`, Python 3.10.5, pytest 9.2.0, pytest-xdist 3.8.0 dans un environnement de qualification isolé. Aucune dépendance du projet n'est modifiée pour cette exécution.

Évaluation DS5 sur cette combinaison : **527 cas, zéro faux montant, 48/48 refus hors périmètre et 12/12 cas du livrable réussis, aucune métrique en baisse**.

Raisons des tests ignorés dans notre environnement :

- SKIPPED [1] src\document_intelligence\tests\test_document_intelligence_ocr_cache.py:293: liens symboliques non autorisés sur ce poste
- SKIPPED [1] src\legal_retrieval\tests\test_legal_secteur_code.py:297: data/raw/txt absent
- SKIPPED [1] src\document_intelligence\tests\test_document_intelligence_ocr.py:431: paddleocr non installé (pip install -r requirements-ocr.txt)
- SKIPPED [1] src\document_intelligence\tests\test_document_intelligence_ocr.py:498: paddleocr non installé (pip install -r requirements-ocr.txt)
- SKIPPED [1] src\legal_retrieval\tests\test_legal_corpus_committed.py:19: raw sources or committed corpus not present

Ces raisons décrivent notre qualification ; elles ne prétendent pas identifier rétroactivement le test ignoré de l’environnement de Ghofrane. Les exécutions LIVE réelles, le middleware déployé et les validations humaines restent distincts. [Bilan structuré](strict_backend_recette_2026_11_29/qualification.json).

Les sept avertissements comprennent cinq dépréciations du plugin anyio/pytest (alias CallSpec2) et deux HeritageAbsent attendus dans des tests qui fournissent volontairement une ancienne entrée absente. Les tests OCR ignorés concernent cet environnement de qualification sans PaddleOCR ; la recette du scan utilise un autre environnement isolé disposant des modèles. Les accents des motifs ont été rétablis à partir de leur message source lorsque la redirection Windows les avait remplacés.

## Expiration des sessions - correction de la revue Oumaima

`AuthenticatedSession.expires_at`, `ServerExecutionRecord.expires_at` et le nouveau `created_at` de la revue utilisent des **timestamps Unix UTC en secondes** (`time.time()`), compatibles avec une expiration de jeton middleware. Le fournisseur strict utilise cette horloge réelle par défaut ; toute horloge injectée pour les tests doit exprimer la même unité et la même origine. Les millisecondes et les valeurs de `time.monotonic()` ne sont pas le format attendu.

L'enregistrement limite l'exécution au minimum entre l'expiration de la session authentifiée et `created_at + 1800`. Une session déjà expirée en temps réel est refusée avant le chargement du plan ; une revue sans timestamp valide doit être renouvelée. Le temps monotone `created` reste réservé à la mesure de durée locale et aux contrôles de durée des sessions en mémoire du parcours historique ; il n'est jamais comparé à une date d'expiration de jeton ou stocké comme expiration stricte.

`MemoryExecutionStore.revoke` lève désormais `BackendTrustError` pour une exécution inconnue, comme `load`.

Le bilan 8 302 / 5 ci-dessus concerne exclusivement la combinaison historique main `81eac42`, antérieure au corpus versionné et aux PR #101/#104/#105. Il ne doit pas être cité comme qualification de la révision actuelle. Une nouvelle qualification et un contrôle de combinaison avec #89 sont consignés séparément après exécution.

Recette ciblée après correction : **81 tests réussis, aucun échec**, en 62,36 s, dont 12 nouveaux cas couvrant les expirations Unix, la borne de revue et la révocation inconnue. Commande : `python -m pytest -q src/orchestrator/tests/test_strict_ds4_backend.py src/orchestrator/tests/test_case_integration.py --tb=short`. Cette exécution ne remplace pas la qualification combinée récente consignée séparément.

La combinaison de recette avec #89 `cc38d2d` passe **116 tests** sans échec après résolution isolée du conflit. Voir [les consignes de fusion](strict_backend_recette_2026_11_29/PR89_MERGE_COORDINATION.md). Les méthodes et contrôles des deux contributions sont préservés ; aucune PR n’est fusionnée dans l’autre par cette vérification.

## Qualification du correctif Unix sur main 5fb669f (avant liaison initiale)

Correction DS1 `8e7b77a`, branche DS4 `9785232`, combinaison isolée avec main `5fb669f` (corpus versionné, PR #101/#104/#105/#107 incluses) : **8389 tests réussis, 5 ignorés, aucun échec**, 7 avertissements, en 818.51 secondes. Les quatre fichiers corrigés sont vérifiés identiques à la branche DS1 ; leurs empreintes sont enregistrées dans [le nouveau bilan](strict_backend_recette_2026_11_29/qualification_current_main.json).

Commande : `python -u -m pytest -q src -n 4 --dist loadfile --tb=short -rs`, environnement isolé de qualification Python 3.10.5 / pytest 9.2.0 / xdist 3.8.0. Pas de nouvelle extraction Gemini ni de qualification LIVE E2E réelle revendiquée. Le mode production, les stockages persistants et la validation humaine restent à raccorder.

Évaluation DS5 : 527 cas, zéro faux montant, 48/48 refus hors périmètre, 12/12 cas du rapport, aucune métrique en baisse. Les raisons exactes des tests ignorés sont conservées dans le bilan structuré ; elles concernent cet environnement et ne valent pas constat sur celui de Ghofrane ou Oumaima.

## Liaison de la préparation à la session middleware - réserve DS4

Une revue destinée au parcours strict conserve maintenant une copie privée de `AuthenticatedSession` dès `prepare`. L'identité doit correspondre exactement à l'acteur fourni ; le type, l'identifiant et l'expiration Unix sont contrôlés avant DS3 puis avant la création de la revue. L'identifiant de session n'est pas exposé dans la réponse publique.

`register_strict_execution` exige cette liaison initiale et compare exactement le `session_id` ainsi que l'organisation, l'utilisateur et le rôle. Le contrôle est répété dans le handoff interne avant de charger le plan ou les échanges DS5. Un même acteur dans une autre session ne peut pas confirmer cette revue dans le parcours strict.

Une revue préparée par le parcours historique, sans session middleware initiale, reste utilisable dans le parcours historique `complete`. Elle est refusée pour l'enregistrement strict : aucune session présentée après coup ne peut lui attribuer rétroactivement une garantie d'authentification. Il faut recommencer la préparation avec le coordinateur serveur de confiance.

L'expiration de l'exécution est bornée par le minimum des expirations middleware initiale et courante et de `created_at + 1800`. Un renouvellement portant le même identifiant ne prolonge pas la durée de la revue initiale.

Le résultat global 8 389 / 5 publié plus haut porte sur `8e7b77a`, avant ce correctif de liaison. Il ne doit pas être présenté comme une nouvelle exécution couvrant ce changement ; la recette de cette correction est consignée séparément. Les limites de middleware déployé, persistance et qualification E2E authentifiée restent inchangées.


### Qualification du correctif de liaison `ffd84b0`

- Combinaison isolée avec main `1d2ea18` : **520 tests réussis, aucun échec**, en 127,94 s (toute la suite DS1, pipeline LIVE DS4 testé par fixtures et fournisseur de couverture).
- Combinaison avec #89 `cc38d2d`, résolution isolée préservant les deux méthodes : **132 tests réussis, aucun échec**, en 50,56 s.
- 16 cas permanents ajoutés depuis la révision revue `05da868`, dont le refus du même acteur dans une autre session avant tout chargement de plan.
- Les quatre fichiers source/tests de la combinaison main sont vérifiés identiques à la branche du correctif. Le [bilan structuré](strict_backend_recette_2026_11_29/qualification_preparation_session_binding.json) conserve leurs empreintes et les commandes.

DS3 et DS2 sont simulés dans les fixtures de ces tests ; DS4 et le handler DS5 sont exécutés localement. Aucun nouveau parcours E2E authentifié en production ni nouvelle extraction Gemini n'est revendiqué. La suite globale n'a pas été réexécutée pour ce dernier ajout : le bilan 8 389 / 5 reste rattaché au correctif Unix antérieur.
