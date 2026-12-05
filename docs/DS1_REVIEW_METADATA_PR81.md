# Revue DS1 de la préparation DS4 — PR #81

Révision DS4 examinée : `817bdd99cfad594f7547f399d328c2be1a385888`.

## Modification DS1

L'adaptateur de recherche directe refuse désormais une réponse positive contenant un pointeur ou une source explicitement non citable. Il ne présente donc pas cette source à l'utilisateur comme citation juridique, même si le producteur renvoie une réponse incohérente. Le parcours de dossier reste distinct : il transmet les sources conformes à DS4, qui conserve les exclusions dans ses diagnostics et les retire du support juridique.

Les métadonnées présentes sont conservées sans valeur de remplacement. Un champ absent reste absent ; une valeur explicitement nulle reste nulle lors du transport générique DS1. Cette conservation ne signifie ni acceptation par les schémas officiels ni preuve de citabilité.

## Vérification intermodules

Treize cas permanents couvrent DS1 et DS4 : article citable, pointeur, contradiction pointeur/citable, source non citable, ancienne réponse, origine hypothétique de date, secteur nul, absence de métadonnées, refus du contrat officiel pour une extension non publiée et contrôle de la recherche directe.

Le parcours testé passe par la confirmation documentaire puis le véritable adaptateur et handler DS4. DS3 utilise un PDF local et un client Gemini simulé ; DS2 fournit une fixture injectée. Aucun nouvel appel LIVE enrichi ni validation juridique humaine n'est revendiqué.

Exécution locale sur cette branche : **13 tests ciblés réussis ; 6 782 tests globaux réussis, 4 ignorés**, aucun échec (`python -m pytest -q src --tb=short`, 51,74 s). Ces résultats décrivent cette révision, pas le main plus récent ni l'environnement OCR de Ghofrane.

Le schéma enrichi est une copie temporaire exclusivement dans les tests. Le fichier officiel DS2 est vérifié inchangé. Les tests sans extension prouvent que la validation de production n'est pas contournée. Le résultat reste préparatoire, avec `legal_conclusion = null` et aucune citation finale provenant d'une source exclue.

## Sémantique confirmée et publication attendue

Mouhib a confirmé les règles : `doc_kind` est un enum non nullable (`article`, `annexe`, `section`, `pointeur`) ; `citable` est un booléen non nullable. `effective_from_origin` et `sector` acceptent une valeur explicitement nulle. Les champs enrichis seront systématiquement présents dans les nouvelles réponses DS2. Les anciennes réponses sans ces champs restent compatibles.

Le test du transport générique avec des valeurs nulles n’autorise pas `doc_kind=null` ou `citable=null` dans le contrat enrichi : il vérifie uniquement l’absence de fabrication de valeurs dans l’adaptateur. Le contrat officiel reste la frontière de validation.

Ghofrane a validé indépendamment les 13 tests à la révision `5c5bcc7` et donné un avis favorable à l’intégration de #90 dans #81. Cette décision technique ne vaut ni fusion dans main ni validation juridique.

Ni le schéma DS2 ni le schéma partagé DS4 ne sont modifiés dans cette correction DS1. Après publication du contrat officiel : aligner les deux schémas, rejouer les tests sans extension temporaire puis vérifier de nouvelles réponses DS2 LIVE. La provenance d'une date et le secteur transmis ne prouvent pas l'applicabilité juridique.

Cette contribution cible la branche de #81 ; elle ne constitue pas une approbation de fusion dans main et ne retire pas son statut Draft.
