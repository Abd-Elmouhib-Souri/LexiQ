# Coordination DS1 / DS4 V9 — qualification locale

## Publication du handoff conjoint #89 / V9 / D43 — décision de coordination

Accord DS1 pour publier la révision exacte `ff8ca1ac51a9855a5089aa8bb1137cfb9d28bba6` sur `ds4/pr89-joint-handoff-integration`, à des fins de revue uniquement. Cet accord ne vaut pas approbation technique du diff ni autorisation de fusion. Lors de la vérification distante, la branche n'est pas listée et GitHub ne trouve pas ce commit ; les 548 tests restent donc attribués au rapport local de Ghofrane, non reproduits par DS1.

Demander avec la publication : base exacte, parents et dépendances #89/#100/V9/D43, rapport `DS4_PR89_V9_D43_INTEGRATION_QUALIFICATION.md`, liste des vingt suites et séparation des corrections fonctionnelles / tests. Ne pas recopier les dépendances collectives ni ouvrir une PR combinée large avant audit du diff.

Points à qualifier après publication :

- Pour chaque fait documentaire effectivement consommé par le calcul ou l'analyse : distinguer valeur citée, admissibilité et confirmation vérifiée côté backend. La seule confirmation obligatoire du salaire de base ne suffit pas à revendiquer une confirmation de tous les faits utilisés. Définir explicitement les autres champs requis, leurs preuves et leurs refus sécurisés.
- Vérifier `requires_joint_consumption` et `parameter_assessments`, conserver les hypothèses dans le contexte et empêcher leur promotion en groupe confirmé dans DS5.
- Préserver les échanges DS2 originaux côté serveur et une association vérifiable entre leurs identifiants, citations et évaluations dans S7/S8 ; documenter comment le relecteur retrouve la page et l'extrait. Ne pas confondre identifiant de source et citation originale intégrale.
- Mouhib vérifie le libellé de `CCS-CONSTRUCTION-METALLIQUE-ART-53BIS-v1` annoncé « Article 53 » ; ne pas renommer ou corriger l'article par déduction côté DS1/DS4. L'applicabilité de cette source reste à vérifier.
- Les fixtures de session, d'autorisation, de Gemini et de confirmation restent identifiées comme simulées. Stockage mémoire et validation humaine S6/S9 demeurent distincts.

État #100 effectivement observé : Ghofrane a maintenant une revue formelle `APPROVED`, tandis que l'ancienne revue Oumaima `CHANGES_REQUESTED` reste affichée. La vérification de la liste complète des PR a expiré côté API ; aucune conclusion supplémentaire n'en est tirée.

Ordre maintenu : finaliser #100, consolider V9/D43, isoler le raccordement conjoint #89 puis qualifier sur la révision commune. L'espace #114 n'active pas automatiquement DS4. Pour les contrats, proposition DS3 avant la validation du 4 décembre, implémentation sur branche séparée après cette validation selon l'accord Hadil.

## Audit de la combinaison publiée D43/V9

La branche `ds4/d43-v9-combined-validation` est maintenant publiée à `7ad73b0ac77da2fc05337c7145257f3db8367489`. Les mentions antérieures « non publiée » décrivent un état historique.

L'ascendance de `9a6648569db55724a4c55c69c77853e5159bdd60` est vérifiée : parents V9 `3761ee4` et D43 `2b2d064`. `7ad73b0` ajoute exclusivement le rapport et `test_d43_secure_handoff_e2e.py`. Réserve documentaire après calcul effectif : SHA-256 du blob Git du test `b4988276e4d71b29474bece82d346255d16e8999ce5d1c4ef08659ab30ed8852`, différent de `d2eee263a3f802e906fbbc3646e9277fe24ca98882de99fd524a216a07543ff4` annoncé dans le rapport. La variante CRLF (`7bc9e31e3317565c76182577cb0a3ff93c1c26ed3d6110c3ff90dfe22ef89d7e`) ne correspond pas non plus. Demander à Ghofrane de réconcilier l'empreinte et sa révision ; aucune corruption n'est déduite de ce seul constat. Le premier bilan avait annoncé prématurément la concordance, corrigée ici.

Le correctif fonctionnel DS4 `358098f` ajoute `42` aux régimes documentaires convertis en entiers `40/42/48` dans la validation métier conditionnelle. Il n'ajoute ni conversion horaire/mensuelle ni calcul SMIG à 42 h.

Le diff vers la consolidation DS4 `23fd50c` comprend 178 fichiers de dépendances : ne pas ouvrir de PR combinée globale. Conserver l'ordre #100, consolidation V9, actualisation D43/V9 et qualification sur révision commune. Le protocole de contexte serveur V9 et l'enveloppe proposée par #89 (`requires_joint_consumption`, `parameter_assessments`) doivent encore être qualifiés ensemble ; la réussite de cette combinaison historique ne suffit pas à affirmer ce raccordement, ni celui de l'espace dossier #114.

Remarque documentaire mineure à transmettre : la mention « nouveau test non encore commité » du rapport est historique ; le test figure bien dans le commit publié. Les évaluations juridiques S9 ne sont pas renseignées par cet audit.

Qualification indépendante DS1 sur `7ad73b0` : **439 tests réussis**, aucun échec, en **353,27 s**. Les 14 suites couvrent le handoff sécurisé D43, la validation métier, les fournisseurs stricts, V9, le parcours dossier, les pipelines conditionnels, la rétrocompatibilité du régime et la normalisation DS3. Le résultat reproduit le total annoncé par Ghofrane sans additionner les campagnes. Aucun nouveau client Gemini réel, middleware de production ou stockage durable n'est qualifié. Le bilan JUnit et l'audit sont conservés séparément dans les artefacts locaux `output/audit_d43_v9_2026_11_30/` ; ils ne sont pas incorporés aux sources juridiques.

## Actualisation du 30 novembre 2026

- V9 est publiée sur `ds4/v9-authenticated-integration` à `3761ee489b6a2d41dc68a013d6843d236080ecff`. Inspection DS1 dans un worktree isolé, sans modification de la livraison DS4.
- Le SHA-256 du **blob Git** du rapport V9 est bien `c9128bd0b8a7525eb35b4d23dbd696f380f460e92812ee41f26e49c01cb413f9`, identique au mail. La copie Windows CRLF a une empreinte différente ; sa normalisation LF retrouve cette même empreinte. Aucune corruption n'est déduite de cette différence de représentation.
- Base commune avec la branche #100 : `f116a2e`. V9 contient donc déjà les corrections DS1 de session. Elle ajoute aussi du code DS1 conditionnel (`strict_ds4_backend.py`, `strict_ds4_handoff.py`, nouveau validateur de plan) : ces modifications doivent être revues conjointement, pas qualifiées de livraison exclusivement DS4.
- Vérification ciblée indépendante : **29 tests du plan conditionnel réussis**, aucun échec, 2,83 s (`python -X utf8 -m pytest -q src/orchestrator/tests/test_strict_ds4_conditional_plan.py --tb=short`). Les 242 tests V9 et les 439 tests combinés restent les résultats rapportés par Ghofrane ; ils n'ont pas été intégralement réexécutés par ce contrôle.
- La branche combinée `ds4/d43-v9-combined-validation` et son commit `7ad73b0` ne sont pas disponibles dans les références distantes inspectées. Demander leur publication et le rapport `DS4_D43_V9_INTEGRATION_QUALIFICATION.md` avant de vérifier les 14 suites, les neuf scénarios négatifs et la nouvelle recette DS3-01 à 42 h.
- #100 reste ouverte en Draft avec la revue formelle Oumaima `CHANGES_REQUESTED`. La levée de réserve DS4 reçue par mail reste consignée ; aucune approbation n'est fabriquée ni contournée.

Ordre retenu : actualiser les revues #100, publier la combinaison pour inspection, isoler les changements conditionnels V9 et les changements de qualification D43, puis intégrer les dépendances dans la consolidation DS4. Rejouer ensuite les suites sur la révision finale commune du poste local. Ni la branche combinée ni les modifications conditionnelles DS1 ne sont fusionnées automatiquement par ce suivi.

Le rapport V9 publié décrit encore DS3-01 à 42 h comme une limitation historique. Il faut conserver ce constat associé à sa révision et renvoyer au nouveau rapport combiné après sa publication, sans réattribuer les résultats 439 à l'ancienne V9.

## Environnement retenu

Achref confirme un **poste local de démonstration**, pour une qualification locale. Cette cible ne constitue pas un environnement de production. Aucun service d'identité externe, stockage durable ou garantie d'authentification de production n'est présumé disponible. Les documents utilisés sont fictifs.

## Points de raccordement DS1 existants

| Besoin V9 | Composant disponible dans #100 | Travail restant |
|---|---|---|
| Session serveur | `AuthenticatedSession`, validation Unix ; `prepare(authenticated_session=...)` ; contrôle de liaison initiale lors de l'enregistrement et du handoff | Choisir un coordinateur local explicite ; annoncer les identités/sessions de démonstration comme telles, sans les appeler authentification de production |
| Autorisation | Dépendance serveur `authorize(actor, case_id, request_id)` ; accès revalidé et résultat exact `True` exigé | Configurer la politique locale côté serveur et tester les refus ; aucun droit issu d'un formulaire ou prompt |
| Exécutions | `MemoryExecutionStore`, copies, contrôle d'expiration et révocation | Adapté à la recette locale ; perte au redémarrage explicitée. Stockage durable non livré et non requis pour prétendre seulement à cette qualification locale |
| Plans / associations | `load_plan(organization_id, case_id, request_id)` ; couverture et corrélation contrôlées | Fournir les plans et associations locaux côté serveur, conserver leur provenance ; aucune association client promue en preuve indépendante |
| Échanges DS5 | `load_salary_exchange(organization_id, case_id, ds5_request_id)` | Sauvegarder les paires officielles complètes, liées au dossier ; ne pas reconstruire les réponses depuis le texte affiché |
| Recherche DS2 | Autorisation avant exécution et fournisseur LIVE sans fallback automatique | Fixer code/corpus/configuration et requêtes ; distinguer appel réel, réponse sauvegardée et réponse simulée |

Les cinq fournisseurs stricts de #100 sont vérifiés dans son périmètre. Les **sept fournisseurs** annoncés dans V9 ne sont pas encore inspectables : le commit local `3761ee4` et ses deux interfaces complémentaires doivent être publiés avant qu'une compatibilité complète puisse être confirmée.

## Publication et ordre d'intégration

1. Ghofrane publie `ds4/v9-authenticated-integration`, son commit `3761ee489b6a2d41dc68a013d6843d236080ecff`, sa base exacte et le rapport `docs/DS4_V9_AUTHENTICATED_INTEGRATION_QUALIFICATION.md`. Empreinte annoncée : `C9128BD0B8A7525EB35B4D23DBD696F380F460E92812EE41F26E49C01CB413F9` ; elle reste à vérifier sur le fichier publié.
2. Actualiser les revues formelles #100. Avis DS4 favorable reçu par email ; l'ancienne revue Oumaima `CHANGES_REQUESTED` reste affichée lors du contrôle. Pas de contournement ni de fusion revendiquée.
3. Intégrer #100 dans la consolidation DS4 après clôture de la revue. V9 doit conserver la séparation des modifications DS1 et DS4 : ne pas recopier les fichiers DS1 et ne pas cherry-pick des dépendances déjà intégrées.
4. Ouvrir V9 en Draft vers `ds4/track-b-compliance-integration` après vérification de son ascendance et de son diff. Si elle dépend des commits #100 non encore présents dans la cible, attendre leur intégration ou documenter une base temporaire ; ne pas présenter ce diff comme DS4 seul.
5. Qualifier la combinaison exacte et enregistrer les révisions, versions, modes d'exécution, résultats, avertissements et tests ignorés. Aucun résultat historique n'est réattribué à cette nouvelle combinaison.

## Recette locale commune à préparer après publication

- Préparation documentaire liée dès l'origine à la session locale, puis sélection explicite des faits admissibles, cités, confiance au moins 0,90.
- Association sujet/document/dossier et couverture attendue établies côté serveur ; conservation des originaux DS3 et des paires DS5.
- Parcours PREPARED et LIVE configuré distingués. Tout Gemini, session ou service d'autorisation simulé est indiqué dans le bilan ; aucune étiquette « E2E authentifiée production ».
- Même acteur/autre session, expiration, accès étranger, révocation, snapshot modifié, document ou échange manquant : refus contrôlé.
- Groupe de transport hypothétique conservé dans le contexte uniquement ; aucune transformation `caller_declared` vers confirmation authentifiée. Qualification #89 séparée tant que son raccordement n'est pas approuvé.
- S7/S8 préservent les réserves et `legal_conclusion=null`. Validation humaine S6/S9 distincte.

## État vérifié

#100 : combinaison isolée `902407b` + DS4 `23fd50c` sans conflit, 97 tests réussis, 68,57 s. Ghofrane rapporte indépendamment 69 tests sur le correctif de session. V9 : 242 tests rapportés par Ghofrane, pas encore reproduits par DS1 ; branche non trouvée parmi les branches GitHub lors de ce contrôle. Le présent document ne livre ni nouveau middleware ni nouveau moteur de stockage et n'active aucun parcours automatique.
