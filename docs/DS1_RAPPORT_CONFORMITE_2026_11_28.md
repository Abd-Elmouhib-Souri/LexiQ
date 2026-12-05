# Livraison DS1 — rapport de conformité Track B v1

Date : 28 novembre 2026. Destinataire : Oumaima, DS5.

## Fonctionnement livré

Après lecture DS3 réelle et confirmation des champs, l'interface propose **Générer le rapport de conformité**. Le rapport utilise une requête `track_b.v1`, opération `rapport_conformite`, et affiche les textes FR/AR produits par Track B sans les reformuler. Les appels de calcul existants restent en `track_b.v0`.

La route locale est `POST /api/document-reviews/report`. Elle ne reçoit ni montant, ni secteur, ni date depuis le client : seulement l'identifiant de revue, la langue, le profil salarié choisi et les choix explicites relatifs aux primes.

## Mapping et protections

- Secteur : profil du salarié sélectionné, sinon paramètres de la carte autorisée. Population : profil ou déclaration utilisateur, avec origine conservée. Le profil est proposé et accepté seulement si son nom complet correspond au nom confirmé et cité sur la fiche (normalisation de casse et d'espaces, sans rapprochement approximatif). Sinon sélectionner aucun profil et déclarer la population explicitement si elle est connue.
- Catégorie, degré imprimé, période, mode de paie et salaire imprimé : champs confirmés de la fiche. Le profil de la carte ne remplace pas une valeur documentaire manquante.
- Ancienneté : fonction commune DS1 sur date d'entrée et période confirmées, sans arrondi à un nombre entier d'années ; `null` si le calcul n'est pas possible.
- Montants en chaînes, devise TND vérifiée pour le salaire de base. Les montants des primes sont repris de DS3, jamais fournis par le navigateur.
- Codes et groupes de primes confirmés séparément par l'utilisateur ; aucun groupe repris de `track_b_defaults`. `condition_remplie` refusé. Groupe inconnu : diagnostic Track B, aucune attribution inventée.
- Champ `null` et sa raison : transmis dans `champs_illisibles` avec le nom Track B. Champ non confirmé, sous 0,90 ou sans citation du même document : non utilisé.
- Revue liée à l'organisation, l'utilisateur, le rôle et la carte. Réponse DS3 v2 validée avec contrôle de mode, request_id, carte et document avant d'autoriser le rapport.
- Les autres pièces ne sont annoncées fournies que si une lecture DS3 vérifiée les a typées, pour le même utilisateur et une pièce toujours présente dans la carte. Aucun type n'est déduit du nom de fichier. Les types d'attestations non pris en charge par DS3 restent manquants.
- Schémas officiels du rapport validés en entrée et sortie. `ok` avec `aucune_ligne_verifiee=true` et citations vides est accepté.
- Textes du rapport affichés avec `textContent`, et conservation des sauts de ligne. Journaux limités aux métadonnées d'exécution.

Chaque ligne de prime extraite doit être admissible et recevoir un code confirmé. Une ligne non cochée, sans code, illisible, sous le seuil ou sans citation bloque le rapport avant tout appel DS5. Une liste partielle n'est jamais envoyée comme liste complète des primes. Un futur rapport acceptant une lecture incomplète nécessiterait une évolution séparée du contrat DS5.

## Recette fiche 01 avec Gemini réel

Base : main `46d7ea3`, incluant #56. Un nouvel appel Gemini réel a été réalisé sur la fiche fictive native, puis le rapport a été généré en français et en arabe via les fonctions API DS1. Les confirmations sont celles de la recette fictive scriptée, distinctes d'une validation métier humaine.

| Point | Résultat observé |
|---|---|
| Lecture DS3 | `ok`, `complete=false` |
| Régime 42 h imprimé | `null`, raison conservée ; aucune conversion inventée |
| Population / catégorie | `admin_tech` / 3 |
| Ancienneté | 6,49589 ans |
| Salaire de base | **641,013 TND/mois — conforme**, citation PDF page 34 |
| Degré imprimé | 2 conservé ; observation de la différence avec le degré 4 déduit de l'ancienneté |
| Transport | **Non vérifiable : GROUPE_NON_LU**, groupe volontairement non confirmé |
| Présence | Conforme pour la ligne confirmée du scénario |
| SMIG | **Non vérifiable : CHAMP_ABSENT**, régime non disponible |
| Rendus | FR et AR produits par Track B |

Il ne s'agit pas d'une déclaration globale de conformité juridique ou fiscale. Les montants imprimés ne sont jamais corrigés automatiquement.

Les preuves synthétiques et les rendus de ce rejeu sont conservés dans `docs/recette_rapport_conformite_2026_11_28/`. Aucun document réel de salarié n'est utilisé.

## Validation automatisée initiale

- `python -m pytest -q src --tb=short` : **6744 réussis, 4 ignorés, aucun échec** (43,74 s).
- 40 cas dans `test_document_conformity.py` : fiche 01, pièges fiche 02, profil/acteur étrangers, provenance DS3, nulls, confiance sous 0,90, citations étrangères, tentatives de modification des montants/secteur/conditions, documents fournis, rapport sans montant vérifiable, refus et incident, identité de réponse, configuration serveur et route HTTP réelle.
- `node --check` sur le JavaScript extrait de la page : syntaxe valide.
- Les tests utilisent Gemini simulé et le vrai moteur DS5 local ; ils sont distincts du rejeu avec Gemini réel décrit ci-dessus. Aucune validation de navigation visuelle complète dans le navigateur n'est revendiquée.

## Corrections après revue DS5 de #85

Les deux blocages ont été corrigés : toutes les lignes de primes doivent être admissibles et codées ; le profil doit correspondre au nom confirmé de la fiche. La fiche 02 (Karim Haddad) refuse désormais le profil Ahmed, même avec une population fournie en parallèle. Sans profil, une population déclarée explicitement conserve l'origine utilisateur et ne remplit pas les champs documentaires nuls.

Le profil fictif de la carte a été précisé de « Ahmed » à « Ahmed Ben Salah » pour permettre une correspondance complète avec la fiche 01 ; une simple correspondance de prénom est refusée.

Les 13 cas de régression supplémentaires couvrent les omissions de primes, les montants/citations/confiances non admissibles, les identités différentes ou non confirmées et le filtrage des profils proposés. Les tests du rapport et de l'application web totalisent **85 réussites**. Le JavaScript passe `node --check`.

Suite complète après correction, sur la branche de #85 basée sur `46d7ea3` : **6 757 tests réussis, 4 ignorés, aucun échec** (44,41 s). Ce décompte ne désigne pas une fusion simulée avec un main ultérieur.

L'évaluation DS5 est stable : 527 cas, zéro faux montant, 48/48 refus hors périmètre et 12/12 cas du livrable réussis, aucune métrique en baisse. Les fichiers du moteur et les contrats DS5 sont inchangés. Les preuves Gemini réel ci-dessus restent celles de la recette initiale ; les nouveaux tests utilisent Gemini simulé.

## Démonstration dans l'interface

Après récupération de cette branche, redémarrer le serveur depuis la racine du dépôt avec Gemini déjà configuré dans l'environnement ou dans le `.env` local :

```powershell
$env:DS3_HANDLER_MODE = 'live'
$env:DS3_STORAGE_ROOT = (Resolve-Path 'src/document_intelligence/evaluation/demo_live/ds3_stockage').Path
$env:DS1_TOOL_TIMEOUT_SECONDS = '120'
python -c "from dotenv import load_dotenv; load_dotenv(); from src.orchestrator.web_app import main; main()"
```

Le délai optionnel est une configuration serveur bornée à 120 secondes ; le défaut reste 10 secondes. Il ne peut pas être modifié par le client.

1. Ouvrir `http://127.0.0.1:8765`, choisir Société Démo Tunis puis fiche 01.
2. Demander l'analyse, comparer les valeurs à la pièce et confirmer les champs admissibles.
3. Dans le formulaire du rapport, sélectionner le profil correspondant au nom confirmé (Ahmed Ben Salah sur la fiche 01), ou aucun profil et déclarer explicitement la population si elle est connue. Le profil Ahmed est refusé pour Karim Haddad sur la fiche 02.
4. Sélectionner chaque ligne de prime et saisir son code confirmé (`prime_transport`, `prime_presence` sur la fiche 01). Une ligne omise ou non admissible bloque la génération. Laisser groupe et conditions inconnus non renseignés.
5. Générer le rapport. Choisir l'arabe dans la langue de la page et relancer pour le rendu AR.

Le mode mock reste utilisable pour la démonstration documentaire mais ne permet pas de produire ce rapport réel. La fiche 02 garde ses pièges : `null`, catégorie `2B` et autres valeurs imprimées ne sont pas remplacés par celles de la carte.

Le raccordement ne modifie ni DS2, ni DS3, ni le moteur DS5, ni leurs schémas partagés. Le dossier DS4 indépendant d'Ahmed Ben Salah reste distinct de ce scénario positif DS5.
