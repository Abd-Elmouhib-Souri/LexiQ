# Contribution DS1 — proposition contrat + fiche de paie

Statut : **proposition à valider collectivement**, pas un contrat publié ni une fonctionnalité activée. Proposition documentaire avant la validation du 4 décembre ; implémentation séparée après cette validation, conformément à la proposition DS3. Aucun schéma partagé ou calcul DS5 modifié par cette note.

## Objectif limité de la première version

Un sujet, un contrat de travail, une fiche de paie, une question. Extraction et revue indépendantes, rapprochement des faits admissibles, comparaison salariale conditionnelle et restitution préparatoire DS4. Une appartenance au dossier ou un type déclaré ne prouve ni l'identité ni l'applicabilité juridique.

L'espace Mon dossier de #114 organise déjà les pièces déclarées. Il ne réalise pas ce rapprochement et ne constitue pas un backend DS4 authentifié. #89, #100, V9/D43 et leurs accords restent des dépendances distinctes.

## Champs : besoins à confirmer, pas clés officielles imposées

| Groupe | Contenu documentaire proposé | Précautions DS1 |
|---|---|---|
| Parties | Salarié, employeur | Présenter l'identité extraite et celle déclarée séparément ; divergences à vérifier |
| Contrat | Libellé imprimé, CDD/CDI normalisé ou null | Pas de CDD déduit d'une date de fin ; pas de normalisation d'un libellé ambigu |
| Dates | Début, fin si présente, signature | Trois champs distincts ; aucune date inventée ni remplacement par date du jour |
| Classification | Emploi/qualification, catégorie, échelon | Pas de population/groupe DS5 déduit du seul intitulé de poste |
| Salaire | Montant contractuel, devise et unité | Distinct du salaire imprimé sur la paie ; pas de TND par défaut si absent ; pas de conversion horaire/mensuelle |
| Travail | Durée imprimée, nombre et unité/régime | Conserver semaine/mois/heure ; 42 h ne devient ni 40 ni 48 ; pas de conversion mensuelle implicite |
| Référentiel | Convention ou secteur textuellement cité | Mention documentaire seulement ; ne prouve pas l'applicabilité d'un code DS2/DS5 |
| Autres clauses | Primes, période d'essai si présentes | Conditions et unités distinctes ; présence d'une clause ne prouve pas sa validité juridique |

Oumaima confirme les paramètres réellement nécessaires aux opérations DS5. Ghofrane confirme les faits requis pour S7/S8. Hadil propose les noms, types, valeurs nulles, normalisations et tests. DS1 ne fixe pas les clés de sa propre initiative.

## Décisions de représentation à prendre avant implémentation

1. Le type officiel déjà prévu dans DS3 est `contrat_travail`. L'UI locale utilise un libellé déclaré interne `contrat_de_travail` : prévoir un mapping explicite seulement après accord, sans transmettre aveuglément ce libellé comme type validé.
2. Un dictionnaire `result.fields` générique ne rend pas les champs eux-mêmes extensibles sans contrôle : le modèle `ExtractedField` actuel est strict et contient notamment value, value_type, confidence, citation_id, unreadable_reason et currency. Ne pas lui ajouter raw_value/original_value/unit unilatéralement.
3. Pour conserver le libellé original et la valeur normalisée, convenir de la représentation réellement acceptée : citation originale conservée côté serveur, champs distincts convenus ou évolution formellement validée du modèle. Le texte complet d'une citation n'est pas toujours un champ original isolé.
4. Confirmer si les types existants acceptent les dates et durées contractuelles, le salaire convenu et son unité. La présence du type document dans l'enveloppe ne valide pas leur interprétation par les consommateurs.
5. CDD/CDI : liste proposée CDD, CDI, null, sous réserve de la convention de casse et des règles DS3 retenues. Le libellé imprimé et sa citation restent disponibles ; absent, ambigu, illisible ou non reconnu => null avec raison.

## Revue et confirmation attendues côté DS1

- Identifier chaque document par un document_id distinct, conserver request_id, card_id/case_id selon le contrat et l'original DS3. Aucun chemin fichier client n'entre dans les échanges.
- Afficher le contrat et la fiche dans deux groupes, avec valeurs, citations, confiance et raisons de null. Ne pas écraser un fait avec celui d'une autre pièce.
- Un champ inférieur à 0,90 reste visible et non éligible au calcul ; les autres règles de citation et d'admissibilité restent nécessaires. Une confirmation humaine ne certifie pas une authenticité officielle.
- Sauvegarder les sélections par document et les lier à leur préparation côté serveur. Ne pas traduire un statut déclaré dans le formulaire en confirmation authentifiée.
- Avant le rapprochement, vérifier l'association document/sujet et les confirmations nécessaires à tous les faits réellement consommés. La question et le nom saisis ne servent pas de preuve de ces faits.
- Comparer uniquement les montants compatibles en devise, unité et période. Une divergence est affichée avec les deux références, sans arbitrage automatique, dette calculée ou correction de pièce.
- Un contrat seul ne déclenche pas un rapport de conformité de fiche. Les paramètres manquants restent des blocages ou des lignes non vérifiables selon le contrat de l'opération.

## Cas d'acceptation à préparer ensemble

| Cas fictif | Résultat attendu |
|---|---|
| CDI explicitement imprimé | Valeur normalisée convenue, citation et confirmation séparées |
| CDD explicitement imprimé | Dates distinctes, aucune prolongation ou qualification juridique déduite |
| Type absent, date de fin présente | Type null ; pas de CDD supposé |
| Libellé ambigu ou non reconnu | Null avec raison, libellé original consultable |
| Salaires contrat/paie différents | Deux faits conservés, divergence documentée, aucune créance automatique |
| Horaires contrat/paie différents | Deux unités/régimes conservés, aucune conversion ni SMIG 42 inventé |
| Citation absente ou étrangère | Fait exclu de l'utilisation établie, diagnostic explicite |
| Confiance 0,89999 / 0,90 | Premier non sélectionnable ; second soumis à toutes les autres règles et à confirmation |
| Personne différente sur les pièces | Pas de liaison automatique au même sujet |
| Session différente à la confirmation | Refus du parcours strict ; pas de promotion rétroactive d'une revue historique |

Critère de clôture : une exécution commune identifiée conserve les deux originaux, les preuves et les confirmations par pièce, les hypothèses DS5 et les réserves DS2/DS4. Les résultats réels/simulés sont explicités. Validation humaine S6/S9 distincte, legal_conclusion et salary_claim restent null tant qu'aucune procédure autorisée ne les établit.

## Hors périmètre de cette contribution

Pas d'activation LIVE de contrat_travail, pas de nouveaux champs officiels, pas de synthèse multi-document branchée par cette note. Extraction DS3, mapping DS4, paramètres DS5 et gestion persistante des revues nécessitent leurs propres revues et implémentations. Cette contribution précise les attentes DS1 et ne préjuge pas de l'accord des partenaires.
