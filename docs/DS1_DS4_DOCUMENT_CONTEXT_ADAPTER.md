# Adaptateur documentaire DS1 vers le composant DS4 multi-documents

## Objet et portée

Après #129, le snapshot DS1 possède les originaux DS3, leurs empreintes, les
confirmations et les identifiants serveur. Ce changement prépare leur transmission
au composant indépendant `build_contract_payroll_context` fourni par Ghofrane.
Il ne contient pas une copie de ce composant DS4 et ne publie pas sa branche.

L’adaptateur reste une dépendance serveur optionnelle. Aucun nouvel endpoint,
aucun login/mot de passe et aucune activation automatique dans web_app.
Le mode local et le refus actuel en l’absence du fournisseur strict restent inchangés.

## Raccordement serveur

```python
# À importer après publication/intégration du composant DS4 qualifié :
from src.track_a_legal.v1_ds3_contract_payroll_context import build_contract_payroll_context

workflow = DossierReviewWorkflow(
    strict_backend=server_backend_factory,
    cards_provider=server_cards_loader,
    contract_context_builder=build_contract_payroll_context,
    load_document_pair=server_plan.load_document_pair,
)
```

`load_document_pair(organization_id=..., case_id=...)` doit lire la sélection
indépendante du serveur et retourner exactement :

```python
{'contract_document_id': '...', 'payslip_document_id': '...'}
```

Les IDs ne sont pas déduits de l’ordre du tableau, des noms de fichiers ou de la
question. Le fournisseur strict reçoit le snapshot initial, complété par
`documentary_context` : un contexte documentaire DS4 et les reçus de revue DS1
séparés. Aucune donnée fournie dans le JSON HTTP ne configure le builder, le plan,
les originaux ou la sélection serveur.

## Contrôles avant appel du composant

- Exactement les deux pièces attendues, types explicites et identifiants distincts.
  Un dossier plus large est refusé par cet adaptateur, jamais réduit silencieusement.
- Correspondance dossier, carte, sujet serveur, evidence_id et référence de pièce.
- Schéma DS3 v2, réponse live/ok, empreinte canonique JSON et case_id original.
- `result.complete is True` pour chaque pièce ; aucune lecture partielle promue.
- Citations distinctes appartenant au bon document.
- Revues non expirées ; nom confirmé identique au sujet, champs confirmés admissibles
  au seuil 0,90 sans arrondi.
- Toutes les primes lues sont confirmées et admissibles ; une prime null, sous le
  seuil, sans citation ou non sélectionnée bloque le passage.

Le builder reçoit des copies. Son résultat doit conserver les originaux, les IDs
et les garde-fous du contexte préparatoire, y compris dans le contexte contractuel
imbriqué. Les confirmations DS1 restent dans `review_receipts` : aucune observation
DS4 n’est mise artificiellement à `user_confirmed=true`, aucune période de paie,
conversion, créance salariale ou conclusion juridique n’est créée. Une expiration
survenant pendant la construction bloque avant la création du backend strict.

## Qualification

Les tests du nouvel adaptateur utilisent des snapshots construits par le vrai
workflow DS1 et des fournisseurs contrôlés. Ils couvrent notamment l’ordre inversé
des pièces, empreintes et références étrangères, les confirmations et confiances,
les primes incomplètes, l’expiration, la non-mutation et les tentatives de promotion
vers une décision automatique.

Contre-vérification séparée dans un worktree isolé avec les deux vrais modules du
ZIP DS4 (six empreintes déjà vérifiées) : le vrai builder documentaire DS4 consomme
le snapshot issu du workflow DS1 sur les réponses Karim capturées. Les requêtes et
réponses originales sont rejouées sans modification ; salaire contractuel et salaire
imprimé restent distincts, grade absent de la fiche conservé, comparabilité juridique
non établie et aucune éligibilité au calcul salarial. Sessions, confirmations et
backend de rapports sont des fixtures explicites ; aucune authentification réelle,
aucun S7/S8 réel ni nouvel appel Gemini/OCR LIVE revendiqué.

## À terminer collectivement

1. Publication/versionnement du composant DS4 et du candidat P0 par Ghofrane.
2. Fournisseur strict consommant conjointement le contexte documentaire et les reçus,
   avec authentification/autorisation indépendantes, sans login local réintroduit.
3. Plan serveur DS2/DS5, références sectorielles/date et échanges salariaux autorisés.
4. Projection multi-documents complète dans S7/S8, puis recette commune sur une révision.

Le builder documentaire n’est pas un service d’authentification ni un producteur de
rapports. `legal_sources_used` et les contrats officiels restent inchangés.

Résultat final sur la base main `527a7c9` : **767 tests orchestrator réussis,
aucun échec, en 101,61 s**, dont **33 tests du nouvel adaptateur**.
Les **5 scénarios JavaScript** d’extraction groupée passent aussi.


## Choix des documents pour la recette commune (retour Hadil)

D44 impose une devise imprimée et vérifiable pour les montants du contrat.
Un salaire ou une prime sans devise établie reste `null / valeur_incoherente` ;
DS3 peut alors rendre `complete=false`, ce qui interdit le contexte strict.
Ce refus est attendu : ne pas ajouter TND, modifier l’original ou forcer complete
à true pour faire passer la recette.

Dans le jeu fictif actuel :

- DS3-C02 et DS3-C07 : salaire de base sans devise établie.
- DS3-C01 et DS3-C08 : prime sans devise établie, même si le salaire de base
  lui-même est exploitable.

Ces quatre contrats sont des cas de refus/lecture partielle, pas les supports du
scénario positif strict. Pour celui-ci, utiliser le contrat scanné Karim fourni
par Wiem, où « 641,013 dinars » est imprimé, et vérifier aussi la complétude de
toutes les primes éventuelles. La fiche correspondante reste une pièce distincte.
Les tests de refus et le seuil de confiance sont conservés.

## État de revue

La préparation de l’adaptateur est prête pour la revue. Ce statut ne signifie pas
activation du fournisseur multi-documents, de l’authentification externe ou des
rapports S7/S8 ; les dépendances collectives ci-dessus restent inchangées.
