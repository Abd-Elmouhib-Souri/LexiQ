# Corrections DS1 indépendantes avant raccordement collectif

Date : 3 décembre 2026. Base : main 944df6e (après #129 et #133).

## Rapport DS5 historique : lecture incomplète refusée

Le parcours dossier de #129 bloquait déjà `complete=false`, mais le rapport de
conformité de l’écran individuel ne conservait pas ce drapeau dans sa revue.
Une prime écartée par DS3 pouvait donc être considérée absente dans le rapport.

La revue conserve maintenant le `result.complete` original et les avertissements.
Le mapper de rapport exige la valeur booléenne explicite `True` ; sinon il renvoie
`INCOMPLETE_DS3_READING`, sans appeler Track B. Le bouton de rapport est désactivé
et un message explique la lecture incomplète. Des primes visibles toutes confirmées,
une liste vide, ou un ancien enregistrement sans drapeau ne permettent pas de contourner
ce contrôle. La confirmation des faits lisibles reste possible pour la revue ; elle
ne transforme pas une lecture incomplète en lecture complète.

Le scénario positif fiche 01 reste disponible. Les anciennes attentes de rapport sur
une fiche 02/DS3-04 incomplète sont remplacées par un refus conservateur ; ses valeurs
null restent visibles et ne sont pas remplies depuis la carte. Les vérifications
historiques du nom/profil et des paramètres de calcul sont conservées.

## Questions naturelles sur la fiche

Les demandes explicites de lecture d’une fiche ou d’un bulletin sont reconnues sans
imposer le mot PDF/document. Exemples : « Analyse cette fiche de paie », « Quel est le
salaire de base sur cette fiche ? » (forme complète testée : « … fiche de paie ? »),
et « استخرج الأجر الأساسي من كشف الأجر ».

Le parseur et le filtre de périmètre utilisent la même détection. Les demandes de
calcul, de simulation, de droit ou de génération d’un livrable restent distinctes.
Aucun mot « fiche » ne suffit seul à accorder une capacité de calcul hors périmètre.
Les tests HTTP/fonctions passent une vraie question au vrai parseur et au vrai DS3
avec Gemini remplacé dans le jeu fictif, sans injecter l’intention attendue.

## Affichage documentaire

La liste « Champs extraits » utilise la raison DS3 : « Absent du document », « Zone
illisible » ou « Valeur lue non exploitable », plutôt que « Illisible / non extrait »
pour tous les null. Les valeurs présentes, y compris zéro, restent inchangées.

## Limites séparées

- Le choix « prime hors convention / non comparable » et la validation d’un mapping
  code/libellé restent à convenir avec Oumaima/DS5. L’interface avertit de ne pas
  remplacer une prime par le code d’une autre. Aucun code ou montant fictif, ni
  suppression d’une ligne imprimée, n’est introduit ici.
- Le classement fin des incidents Gemini en « service indisponible » n’est pas modifié
  dans cette livraison ; les mécanismes d’erreur existants restent actifs.
- Aucun moteur DS2/DS5, contrat partagé, OCR, login ou autorisation n’est modifié.
- Le fournisseur multi-documents et les rapports S7/S8 sont une intégration distincte,
  préparée dans #134 avec le composant DS4 ; aucune activation E2E complète ici.

## Vérification

Tests de non-régression : primes écartées avec avertissement/complete=false, absence
du drapeau, booléens invalides, refus avant fournisseur, noms/profils et fiches pièges,
lecture FR/AR et préservation des demandes de calcul/droit/génération.

Tests JavaScript : dix assertions d’affichage/état du bouton de rapport et cinq
scénarios d’extraction groupée. Aucun appel Gemini/OCR LIVE ajouté à cette recette.

Qualification finale : **765 tests orchestrator réussis, aucun échec, en 105,69 s** ;
**10 assertions JavaScript de revue documentaire** et **5 scénarios d’extraction
groupée** réussis. Syntaxe JavaScript et diff vérifiés.
