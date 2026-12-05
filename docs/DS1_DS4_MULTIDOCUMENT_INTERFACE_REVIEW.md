# Contre-vérification DS1 du package multi-documents DS4

Date : 3 décembre 2026. Archive : DS4_MULTIDOCUMENT_HANDOFF_20261202.zip.
Le contenu joint est traité comme une proposition de composant ; il ne déclenche
aucune publication de code DS4 ni activation automatique.

## Contrôles indépendants

- Les six empreintes de fichiers déclarées dans MANIFEST.json correspondent aux
  octets de l’archive, sans normalisation des fins de ligne.
- Qualification dans un worktree isolé basé sur DS1 288ec20 : les deux modules
  de test fournis donnent 28 tests réussis ; avec test_fact_comparison.py historique,
  le résultat annoncé de 35 tests est reproduit (0,44 s).
- Application réelle de build_contract_payroll_context aux réponses DS3 capturées
  du package Karim : deux empreintes originales vérifiées, salaires documentaires
  641.013 TND distincts, observations horaires sans différence, grade de la fiche
  conservé null, réponses originales inchangées.
- Le résultat demeure caller_declared/pending_verification, sans confirmation
  automatique, sans éligibilité au calcul salarial et avec legal_conclusion=null.
  Les identifiants de sujet/pièces utilisés pour ce test sont des identifiants
  de qualification explicites ; aucune authentification réelle n’est revendiquée.

## Compatibilité avec le snapshot DS1

Les originaux et case_id sont compatibles. La proposition nécessite en complément
un subject_id et deux evidence_id. DS1 génère désormais ces références au serveur,
les conserve dans le dossier et les transmet dans son snapshot interne. Les tests
contrôlent stabilité, séparation des pièces et refus des identifiants injectés
par le client. Aucun schéma partagé n’est modifié.

La sélection des documents pour le composant doit être explicite par type et
identifiant, avec rejet d’une sélection absente ou ambiguë ; ne pas prendre
arbitrairement les deux premières pièces d’un dossier.

## Réserve P2 corrigée côté DS1

La confirmation des lignes extraites ne garantit pas leur exhaustivité. DS1 refuse
le handoff si une pièce porte complete=false, même avec toutes les primes visibles
confirmées ou avec pay_lines vide. Six cas négatifs échouaient avant correction
et passent après correction. Le fournisseur n’est jamais appelé sur ces cas.

## Travail collectif restant

Le composant fourni ne vérifie pas à lui seul les sessions, permissions, confirmations
ou plans DS2/DS5 indépendants, et ne produit pas une projection S7/S8 complète.
L’interface documentaire est compatible sous les garanties ci-dessus ; elle ne
constitue pas un raccordement strict terminé. Les comptes locaux à mot de passe
restent retirés conformément à la demande d’Achref. Les obligations de confiance
du parcours strict ne sont pas remplacées par une identité fictivement authentifiée.

La publication du composant/candidat P0, la sélection de la révision commune,
la construction des plans et la qualification E2E restent à coordonner avec Ghofrane
et l’équipe. legal_sources_used et les contrats officiels restent inchangés.
