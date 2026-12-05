# Évaluation — DS3 Document Intelligence

Ce dossier contient les **jeux de référence et les métriques de DS3**. L'évaluation n'est pas un rôle séparé : chaque
rôle évalue son propre domaine. Les décisions et les résultats datés sont dans `docs/DECISIONS.md` (D36 pour
l'extraction, D106 pour l'OCR).

## Contenu

| Chemin | Contenu |
|---|---|
| `fictive_documents.py` | Génère les fiches **fictives** (mention « DOCUMENT FICTIF »), le jeu de référence et le registre des sources, à partir d'une seule description par fiche. `NEEDS_OCR` (les scans) y est calculé. |
| `golden_sets/ds3_golden.v0.json`, `golden_sets/sources_documents.csv`, `golden_sets/documents/` | Jeu de référence fictif : 10 cas (DS3-01 à DS3-10) : français, arabe natif, bilingue, format logiciel, heures supplémentaires, pièges, 2 scans, 1 facture refusée. |
| `golden_sets/ds3_golden_reels.v0.json`, `golden_sets/sources_documents_reels.csv` | Jeu de référence **réel** : 4 fiches publiques (Scribd, usage interne accordé par l'encadrant), pseudonymisées. Seules les valeurs attendues sont versionnées ; les PDF restent **hors du dépôt**. |
| `fictive_contracts.py`, `golden_sets/ds3_golden_contrats.v0.json`, `golden_sets/sources_contrats.csv` | Contrats de travail **fictifs** (D44) : 8 cas (DS3-C01 à DS3-C08) : CDI, CDD, type absent avec date de fin, contradiction salariale et divergence d'horaire avec la fiche 01, salaire « selon la grille », contrat en arabe, contrat en DOCX (D45). |
| `fictive_invoices.py`, `golden_sets/ds3_golden_factures.v0.json`, `golden_sets/sources_factures.csv` | Factures **fictives** (D112) : 6 cas (DS3-F01 à DS3-F06) : facture complète, arabe, en euros, total TTC faux, exonérée sans total hors taxes, DOCX avec tableau. |
| `fictive_tableurs.py`, `golden_sets/ds3_golden_tableurs.v0.json`, `golden_sets/sources_tableurs.csv` | Fiches de paie **fictives** en tableur (D113) : DS3-X01 (XLSX : dates, formats, formules, feuille et rangée masquées) et DS3-X02 (CSV « ; », Windows-1256). |
| `fictive_grids.py`, `golden_sets/ds3_golden_grilles.v0.json`, `golden_sets/sources_grilles.csv` | Grilles de salaires **fictives** (D114) : française, arabe de droite à gauche, case vide, XLSX, et une fiche de paie sans grille (refus). Notées case par case. |
| `xlsx_writer.py` | Écrit de petits XLSX fictifs sans dépendance (DS3-X01, tests du lecteur de tableurs). |
| `docx_writer.py` | Écrit de petits DOCX fictifs sans dépendance (contrat DS3-C08, tests du lecteur DOCX). |
| `check_golden.py` | Contrôle le jeu de référence et le registre (identifiants, formats, anonymisation) avant de les partager. |
| `run_gemini_eval.py` | Évaluation avec le vrai Gemini : chaque champ est classé `correct`, `faux`, `silence` ou `invention` (le plus grave). |
| `profil_ocr.py` | Temps de l'OCR (partie A) sur les 2 scans fictifs, réglage par réglage (image entière, langue donnée, détecteur 2000 ou 1600 px, 200 DPI) : temps, nombre de lectures, valeurs retrouvées. Sans Gemini. A décidé D116. |
| `demo_live/` | Stockage de démonstration pour DS1 → DS3 LIVE → DS5 (fiches fictives 01 et pièges), voir `demo_live/LISEZMOI.md`. |
| `results/` | Réponses complètes des évaluations, **ignorées par Git** (elles citent le texte des documents). |
| `bilans/` | Bilans **versionnés** de chaque évaluation (depuis D115, aussi le modèle qui a répondu, le niveau de réflexion, les jetons, le coût estimé et la latence de Gemini, par cas et au total) : date, jeu de référence et son empreinte SHA-256, modèle, commit, statut de chaque cas et verdict de chaque champ (`correct`, `faux`, `silence`, `invention`), temps de traitement de DS3 par cas (`duree_ms`) et résumé `temps_ds3` (médiane, P95, maximum, part sous 20 s, la cible du cahier des charges), sans aucune valeur, citation ni avertissement. C'est ce qui permet à un relecteur de vérifier les chiffres publiés. |

## Commandes (depuis la racine du dépôt)

```powershell
python -m src.document_intelligence.evaluation.fictive_documents      # régénère fiches, jeu de référence et registre
python -m src.document_intelligence.evaluation.check_golden           # contrôle le jeu de référence
python -m src.document_intelligence.evaluation.run_gemini_eval        # 8 cas sans OCR (clé Gemini dans .env)
python -m src.document_intelligence.evaluation.fictive_contracts      # régénère les contrats fictifs (D44)
python -m src.document_intelligence.evaluation.run_gemini_eval --contrats   # 8 contrats fictifs (dont 1 DOCX)
python -m src.document_intelligence.evaluation.fictive_invoices       # régénère les factures fictives (D112)
python -m src.document_intelligence.evaluation.run_gemini_eval --factures   # 6 factures fictives
python -m src.document_intelligence.evaluation.fictive_tableurs       # régénère les fiches XLSX et CSV (D113)
python -m src.document_intelligence.evaluation.run_gemini_eval --tableurs   # 2 fiches de paie (XLSX, CSV)
python -m src.document_intelligence.evaluation.fictive_grids          # régénère les grilles fictives (D114)
python -m src.document_intelligence.evaluation.run_gemini_eval --grilles    # 5 grilles (dont 1 refus)
python -m src.document_intelligence.evaluation.run_gemini_eval --thinking medium --pause 8   # autres réglages (D115)
python -m src.document_intelligence.evaluation.profil_ocr          # temps de l'OCR des 2 scans, 5 réglages (D116, sans Gemini)

$env:DS3_OCR_INPROCESS = "1"                                          # scans, avec le vrai PaddleOCR
python -m src.document_intelligence.evaluation.run_gemini_eval --cases DS3-03 DS3-10
Remove-Item Env:DS3_OCR_INPROCESS

python -m src.document_intelligence.evaluation.run_gemini_eval --reels <dossier des fiches réelles pseudonymisées>

# refait le bilan publiable d'une évaluation déjà enregistrée, sans appeler Gemini
python -m src.document_intelligence.evaluation.run_gemini_eval --rescore src\document_intelligence\evaluation\results\gemini_<jeu>_<AAAAMMJJ_HHMMSS>.json
```

Après une régénération, les PDF déjà commités peuvent changer d'octets sans changer de contenu : ne commiter que les
fiches modifiées. `test_golden_file_is_up_to_date` vérifie que le JSON correspond au générateur.

## Règles

- Seuls des documents fictifs, ou des fiches publiques **pseudonymisées** avec l'accord de l'encadrant, sont envoyés
  à Gemini. Jamais un document Tradrly sans cet accord (NDA), jamais un document non pseudonymisé.
- Les valeurs attendues suivent le contrat ds3.v2 : une valeur que le contrat impose à `null` (année sur 2 chiffres,
  D33 ; mot à interpréter comme « CDD », D34) est attendue `null` ; une valeur lisible que DS3 ne trouve pas encore
  reste attendue, et compte comme un `silence`.

## Derniers résultats (29/11/2026, détail dans D36, bilans dans `bilans/`)

| Jeu | Statuts attendus | Champs corrects | Faux | Silences | Inventions |
|---|---|---|---|---|---|
| Fictif, 8 cas sans OCR | 8/8 | 120/120 | 0 | 0 | 0 |
| Fictif, 2 scans (vrai PaddleOCR) | 2/2 | 24/30 | 0 | 6 | 0 |
| Réel, 4 fiches pseudonymisées | 4/4 | 51/55 | 0 | 4 | 0 |

Les silences des scans viennent des chiffres perdus par l'OCR arabe (DS3-03) ; ceux des fiches réelles, du mois et de
l'année imprimés sur deux lignes (R01A, R01B).
