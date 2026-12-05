# Recette de bout en bout DS1 → DS3 → DS5, en live (03/12/2026)

But : vérifier sur le code de `main` (après les PR #120 à #127) qu'un document téléversé dans l'interface locale est lu
par le vrai DS3 (Gemini 3, OCR PaddleOCR), confirmé par l'utilisateur, puis utilisé par le rapport de conformité de DS5.
C'est le test « E2E LIVE » qui manquait à DS3. Documents **fictifs uniquement** (golden set DS3), aucun document
Tradrly.

## Conditions

- Interface : `python -m src.orchestrator.web_app`, poste Windows de Hadil, Python 3.13, CPU.
- Variables : `DS3_HANDLER_MODE=live`, `DS3_STORAGE_ROOT` et `DS3_CACHE_DIR` (dossiers locaux vides),
  `DS1_TOOL_TIMEOUT_SECONDS=30`. Clé Gemini lue dans le `.env` (voir constat 1).
- Carte : « Société Démo Tunis » (secteur `METALLURGIE_BATIMENT`). Question : « Analyse ce document PDF ».
- Parcours : téléversement → lecture DS3 → écran de revue (seuil 90 %) → confirmation des champs et des codes de
  prime → « Générer le rapport de conformité » (DS5, `rapport_conformite`).

## Résultats

| Test | Document | Lecture DS3 | Comparaison au jeu de référence | Rapport DS5 | Temps |
|---|---|---|---|---|---|
| A | `paie_fictive_01_fr.pdf` (PDF natif) | live, 14 champs cités, `sub_category` null avec raison | identique à DS3-01 (14 champs, 2 primes) | produit : 1 conforme, 3 non vérifiables avec leur raison, 1 absente signalée | non chronométré |
| B | `paie_fictive_02_tampon.pdf` (natif + tampon en image) | live, zone image lue par l'OCR (1 ligne), 12 champs cités, CNSS et ancienneté null avec raison | identique à DS3-02 (CNSS attendue null, 2 primes) | produit, mais voir constat 2 | environ 40 s |
| C | `paie_fictive_10_fr_scan.pdf` (scan) | live, OCR de la page (12 lignes), 14 champs cités, confiance 96,0 à 99,9 % | identique à DS3-10 (14 champs, 1 prime) | produit : 1 conforme (SMIG 48 h), 2 non vérifiables, 2 absentes signalées | non chronométré (OCR de page sur CPU, D42) |

Sur les trois documents : **aucune valeur inventée**, chaque valeur rendue porte sa citation (page et ligne
imprimée), les champs absents restent vides avec leur raison, et le rapport DS5 ne présente aucune somme comme due.
Le passage par DS1 est vérifié (route `document_intelligence.analyze_document`, source DS3 « live », seuil 90 %).

## Constats

1. **`web_app` ne charge pas le `.env`.** En mode live, la clé Gemini manquait et l'interface affichait « Une erreur
   technique est survenue ». Contournement utilisé : lancer
   `python -c "from dotenv import load_dotenv; load_dotenv(); import runpy; runpy.run_module('src.orchestrator.web_app', run_name='__main__')"`.
   Correction proposée (DS1) : charger le `.env` au démarrage de `web_app`, comme `service.py` et `run_gemini_eval.py`.
   Une erreur Gemini devrait aussi s'afficher comme service indisponible, pas comme erreur interne.
2. **Prime sans code dans la convention (test B).** « Prime de rendement 80,000 » est lue et citée par DS3, mais
   n'a aucun code DS5. Le rapport reste bloqué tant que chaque ligne n'a pas de code, donc l'utilisateur doit en
   taper un faux. Avec `prime_presence`, le rapport affiche « Prime de présence : conforme, montant imprimé
   80,000 ». Rien ne signale que le code ne correspond pas au libellé imprimé. Propositions (DS1 et DS5) : un choix
   « hors convention / non comparable », sans verdict et sans blocage ; un avertissement quand le code ne correspond
   pas au libellé.
3. **Question routée vers un calcul.** « Analyse cette fiche de paie » ou « Quel est le salaire de base sur cette fiche
   de paie ? » sont routées vers une demande de précision ou un calcul DS5, pas vers DS3. Il faut un mot comme
   « document », « PDF » ou « fichier ». À signaler à DS1 (mots-clés de `intent.py`).
4. **Délai DS1 par défaut de 10 s.** C'est trop court pour une lecture live (DS3 : médiane 7,7 s, P95 jusqu'à 12,5 s
   sur les bilans finaux). La recette utilise 30 s.
5. **Affichage DS1.** Dans la liste « Champs extraits », un champ absent du document est affiché « Illisible / non
   extrait ». La raison réelle (`value_missing`, absent du document) n'apparaît que dans l'écran de revue.

## Ce que cette recette ne couvre pas

- Le passage strict vers DS4 (analyse de dossier, PR #129 en brouillon) n'est pas raccordé : il n'est pas testé ici.
- Pas de validation juridique : le rapport DS5 compare la fiche à la convention, il ne conclut pas.
- Temps mesurés à la main, sur un seul poste CPU. Les temps de DS3 seul sont dans les bilans finaux (D36, D44, D112 à
  D114).
