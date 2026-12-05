# Dossier : revue multi-pièces et raccordement strict DS4

## Livraison DS1

L'espace « Mon dossier » accepte les contrats et fiches PDF/PNG/JPEG déjà pris en
charge par l'import local. Le type interne `contrat_de_travail` est envoyé à DS3
comme `expected_type=contrat_travail`. Les autres pièces restent explicitement
non raccordées. Le service DS3 réel est appelé par document, avec les seules
métadonnées de la carte autorisée. Le `case_id` est l’identifiant serveur du
dossier, transmis dès la requête DS3 initiale, même sur une carte COMPANY. Le
contrat officiel ds3.v2 est validé avant l’appel. Le retour doit conserver cet
identifiant ; aucune réponse historique sans ce lien n’est réécrite : il faut
relire la pièce.

La lecture garde le TIMEOUT réessayable D42 : l'interface attend sur la même
pièce, toutes les huit secondes, au plus seize minutes, sans nouvelle importation.
Un refus ou incident non-TIMEOUT ne provoque pas de relance automatique. Arrêter
l'attente du navigateur ne tue pas un processus OCR déjà lancé.

Chaque pièce a sa revue indépendante, ses citations et sa sélection explicite.
Une valeur absente, une citation étrangère ou une confiance inférieure à 0,90
empêche sa confirmation. Le nom confirmé doit correspondre au nom déclaré du
dossier ; ce contrôle conservateur n'authentifie pas l'identité. Le lien avec la
pièce doit également être confirmé. Les originaux DS3 restent côté serveur et
ne sont jamais remplacés par des réponses envoyées depuis le formulaire.

Les revues sont locales, en mémoire et bornées à trente minutes. Une référence
documentaire modifiée, une perte d'autorisation ou une session de préparation
différente invalide la revue. Ajouter des pièces invalide le contexte de revue
précédent : relire et confirmer le dossier actualisé. Une lecture répétée dans
le même contexte conserve sa revue et ses confirmations.

## Ports serveur à configurer avec DS4

`DossierReviewWorkflow(strict_backend=...)` reçoit exclusivement un fournisseur
configuré côté serveur. Sa signature est :

```python
backend = strict_backend(snapshot=server_snapshot, session=authenticated_session)
result = backend.run(live=True)
```

Le snapshot **interne DS1**, qui n'est pas un contrat Track A officiel, contient
le dossier, la question déclarée et, par pièce, la référence documentaire de la
carte, la réponse DS3 originale, son empreinte JSON canonique, l'identifiant de
revue, les noms des champs confirmés et l'expiration de revue. Cette empreinte
porte sur la réponse JSON ; ce n'est pas une empreinte du fichier original.
`association_status=user_confirmed` signifie une confirmation utilisateur du
lien documentaire, pas une association authentifiée indépendamment.

Dans le serveur web, `_DOSSIER_SESSION_RESOLVER(handler)` est un port réservé à
un middleware : il doit renvoyer une `AuthenticatedSession` vérifiée et une
autorisation actuelle. Aucun identifiant de session ni fournisseur venant d'un
JSON client n'est accepté. Toutes les revues doivent appartenir à cette même
session depuis leur préparation. Une revue locale sans middleware ne peut pas
devenir rétroactivement authentifiée.

Le fournisseur DS4 doit vérifier indépendamment : les autorisations du dossier,
les associations document/personne, les confirmations et leur intégrité, la
couverture de **toutes** les pièces, le plan de recherche DS2, les échanges DS5
et le contexte conditionnel conjoint. Il doit conserver le salaire contractuel
distinct du salaire imprimé sur la fiche, ainsi que leurs unités et contradictions.
Il ne doit pas déduire une date de calcul d'une date du contrat.

Les rapports retournés utilisent les noms existants `deliverable_s7` et
`report_s8`, doivent porter le bon `case_id`, conserver `legal_conclusion=null`
et `lawyer_validated=false`, et annoncer une couverture de toutes les pièces.
La présence explicite de ces deux garde-fous est exigée dans chacun des deux
rapports. La sélection, l’expiration et les autorisations documentaires sont
revérifiées avant restitution. Le serveur web recharge les cartes avec
`cards_provider` après l’exécution et compare leurs références aux revues
initiales ; une référence modifiée ou un accès perdu bloque la restitution.
Ce rechargement local ne remplace pas le service externe d’autorisation attendu.

## Limite de réalisation avant la validation

**Par défaut, aucun middleware authentifié ni fournisseur multi-documents n'est
configuré.** Le bouton de vérification affiche les raisons précises du blocage
et ne produit aucun rapport synthétique présenté comme réel. Le backend strict
de #100 traite une seule réponse documentaire ; le mapping DS4 existant des
faits monétaires exige une période de fiche de paie. Il ne faut ni ajouter une
période fictive au contrat ni réutiliser son salaire comme salaire de la fiche.

La revue locale de contrat + fiche est réalisable avec cette livraison. Pour
clore l'analyse complète, Ghofrane et Achref doivent raccorder le fournisseur
multi-documents à partir de la consolidation V3/V7 validée, résoudre le contexte
DS2/DS5 indépendant, puis exécuter la recette de bout en bout sur une même
révision. La décision collective sur `legal_sources_used` reste séparée.

La démonstration principale de la fiche 01 et ses calculs DS5 restent disponibles
dans l'espace d'analyse historique. Aucun déploiement, changement de contrat
partagé ou activation de FT OCR n'est effectué par cette livraison.

## Vérification de cette livraison

Tests ciblés : `test_dossier_analysis.py`, `test_demo_dossiers.py`,
`test_demo_upload.py`, `test_web_app.py` et `test_document_intelligence_adapter.py`.
Ils couvrent notamment le vrai lecteur et la chaîne DS3 sur deux PDF fictifs
(Gemini remplacé), les vraies routes HTTP locales, la provenance étrangère, le
seuil 0,89999, les sessions différentes, la non-promotion d'une revue locale,
les expirations, la mutation des références et les résultats DS4 hors périmètre.

Le succès du port DS4 est testé avec un fournisseur contrôlé : ce n'est pas une
qualification du véritable backend DS4 multi-documents. Aucun nouvel appel LIVE
Gemini ni OCR réel n'est revendiqué. Le JavaScript est vérifié par `node --check`
et l'espace dossier a été inspecté visuellement dans l'aperçu local séparé.

Résultat du dernier passage : **131 tests réussis, aucun échec**.
Le contrôle du diff ne signale pas d'erreur d'espacement. Ce résultat concerne
les cinq suites ciblées, pas une recette globale ou de production.


## Revue des primes (retour Hadil)

Les deux profils exposent aussi `pay_lines`, leurs montants, citations, confiances
et raisons d’absence/rejet dans la revue. `complete=false` déclenche un bandeau
« Lecture incomplète » ; les avertissements DS3 sont affichés.

Le formulaire confirme séparément les indices des primes sélectionnées via
`confirmed_pay_lines` (liste d’entiers indexés à partir de zéro). Une prime n’est
sélectionnable que si son montant est présent, sa confiance est au moins 0,90
sans arrondi, et sa citation non vide appartient à la pièce. Les primes ne sont
pas précochées. Un ancien appel de confirmation sans cette liste conserve une
sélection vide : aucune confirmation implicite n’est créée.

Le handoff actuel refuse toute pièce ayant une prime non confirmée ou non
admissible. Une prime illisible n’est jamais assimilée à une prime absente, et
une liste partielle n’est pas transmise comme une lecture complète. Les réponses
DS3 restent intégralement inchangées. Le snapshot interne contient la sélection
explicite et `pay_line_review_status` (`all_confirmed` ou `no_lines`) ; ce ne sont
pas des ajouts au contrat DS3 ou Track A. La sélection des primes est revérifiée
après exécution pour détecter une modification pendant l’analyse.

Un parcours DS4 limité aux diagnostics pour des primes non confirmables pourra
être convenu séparément ; il n’est pas activé implicitement ici.


## Accès à la démonstration

À la demande d’Achref, le formulaire de connexion et le middleware local à mot
de passe ont été retirés. La revue locale reste accessible directement. Les ports
serveur de confiance existants sont conservés ; aucun compte de démonstration
n’est présenté comme une identité authentifiée. Le fournisseur DS4 et les garanties
requises restent à raccorder indépendamment de cette simplification de l’interface.


## Lancer la lecture de plusieurs pièces

Le bouton « Extraire toutes les pièces » lance les pièces prises en charge qui
n’ont pas encore de revue, avec deux demandes indépendantes au maximum. Contrat
et fiche sont demandés ensemble ; chaque résultat apparaît dès qu’il est prêt,
sans attendre les autres. Les erreurs restent propres à la pièce concernée. Seuls
les TIMEOUT réessayables D42 provoquent une nouvelle tentative sur la même référence.
L’arrêt annule l’attente du navigateur, pas un OCR serveur déjà lancé ; les résultats
obtenus restent disponibles. Relancer ignore les pièces déjà lues/confirmées.

L’OCR conserve sa file d’attente et sa limite de parallélisme serveur : ce bouton
ne promet pas deux lectures Paddle simultanées et ne modifie pas le contrat DS3.
Les champs, primes et citations restent séparés par document, avec confirmation
explicite pour chaque pièce. Les sélections en cours sont préservées lorsque le
résultat d’une autre pièce arrive.

Vérification du coordinateur navigateur :
`node src/orchestrator/tests/js/dossier_batch.test.cjs` — cinq scénarios couvrant
lancement indépendant, résultat rapide avant le lent, erreur isolée, réessais,
concurrence bornée, annulation et délai maximal.


## Exhaustivité DS3 avant handoff strict

La confirmation des primes visibles ne prouve pas que DS3 les a toutes conservées.
Une prime écartée peut n’exister que dans les avertissements, avec `complete=false`.
Le handoff exige donc `result.complete is True` pour **chaque pièce**, même lorsque
`pay_lines` est vide ou toutes ses lignes sont confirmées. Sinon il refuse avant
l’appel du fournisseur, indique la pièce incomplète et invite à examiner les
avertissements. Les originaux et diagnostics restent intacts. `all_confirmed`
et `no_lines` ne sont pas produits pour une pièce incomplète.

Ce contrôle conservateur bloque aussi les lectures incomplètes pour d’autres
raisons. Une revue humaine ne change pas artificiellement `complete` et ne suffit
pas à contourner ce refus : une nouvelle lecture complète ou un futur parcours
explicitement convenu est nécessaire. Aucun compteur de primes rejetées n’est
ajouté au contrat DS3.


## Identifiants internes pour l’interface DS4 proposée

DS1 attribue un `subject_id` opaque à la création du dossier et un `evidence_id`
distinct par pièce lors de l’ajout. Ces identifiants sont générés au serveur,
stables tant que le dossier existe en mémoire, non déduits du nom et non acceptés
depuis le JSON client. Ils ne prouvent ni l’identité ni une association authentifiée.
Le snapshot ajoute `subject_id` et `documents[*].evidence_id`, en conservant les
réponses originales et leurs empreintes. Le dossier inclut également son subject_id.

Correspondance avec `build_contract_payroll_context` proposé par Ghofrane :

- `case_id` : `snapshot.dossier.dossier_id` (identique au case_id DS3 initial).
- `subject_id` : `snapshot.subject_id`.
- `contract_evidence_id` / `payslip_evidence_id` : evidence_id des deux pièces.
- `contract_response` / `payslip_response` : originaux response des pièces choisies
  explicitement par leur `result.document_type`, jamais par l’ordre du tableau.

Cette correspondance est une préparation d’interface, pas l’activation d’un fournisseur
DS4, d’une recherche DS2, d’un calcul DS5 ou d’un rapport S7/S8. Voir la qualification
indépendante du package dans `DS1_DS4_MULTIDOCUMENT_INTERFACE_REVIEW.md`.


## Démarrage web LIVE et retours de recette #130

`python -m src.orchestrator.web_app` charge désormais le `.env` au démarrage,
sans remplacer les variables déjà définies dans le shell. Le délai serveur par
défaut passe à 30 secondes ; `DS1_TOOL_TIMEOUT_SECONDS` reste configurable de
1 à 120 secondes. Une valeur invalide retombe sur 30 secondes. D42 reste distinct :
un OCR en cours retourne un TIMEOUT réessayable, sans augmenter implicitement
la durée d’une lecture OCR.

La prime lue mais sans code conventionnel reste une limite à coordonner avec DS5.
Ne jamais la rebaptiser avec un code faux, par exemple rendement → présence.
Le choix « non comparable », sa représentation dans le rapport et un contrôle
cohérent code/libellé nécessitent un accord de mapping avec Oumaima. Aucun code
fictif, aucune liste partielle et aucune modification DS5/contrat ne sont introduits
par ce correctif. Les autres observations de la recette #130 (routage des phrases,
libellés des champs absents, catégorisation des erreurs Gemini) restent distinctes.

Qualification après corrections de démarrage : **734 tests orchestrator réussis,
aucun échec, en 66,52 s**. Les tests de fallback du timeout ont été actualisés
pour le défaut de 30 s. Aucune nouvelle extraction OCR/Gemini LIVE revendiquée.
