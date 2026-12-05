# DS3 — Document Intelligence (`src/document_intelligence/`)

- **Co-owners** : Hadil Lajili (partie B : lecture native, extraction vérifiée, service, jeu de référence) et Wiem
  Saafi (partie A : OCR PaddleOCR, cache D42, expérience Transfer Learning / Fine-Tuning).
- **Catégorie** : Foundation.
- **Contrat** : `ds3.v2` ([`docs/CONTRACT_DOCUMENT_INTELLIGENCE_V2.md`](../../docs/CONTRACT_DOCUMENT_INTELLIGENCE_V2.md)),
  utilisé en LIVE par DS1 (`src/orchestrator/document_intelligence_adapter.py`) et DS4.

## Rôle

DS3 lit un document envoyé par l'utilisateur (aujourd'hui une fiche de paie, un contrat de travail, D44, ou une
facture, D112, en PDF, image, DOCX, D45, XLSX ou CSV, D113) et rend ses champs (salaire de base, brut, CNSS, catégorie, échelon, régime horaire, période…), **chacun avec sa citation** : page,
rectangle (`bbox`) et texte exact de la ligne. Règle « Citation ou Silence » : une valeur qui ne peut pas être
retrouvée dans le document est rendue `null`, avec une raison (`unreadable_reason`), jamais devinée.

```
document ─► lecture native du PDF (partie B) ─► OCR des zones en attente (partie A, si disponible)
         ─► Gemini localise chaque valeur ─► le code vérifie qu'elle est imprimée dans la ligne citée (D32)
         ─► normalisation par règles fixes (D33) ─► réponse ds3.v2 avec citations
```

## Structure

| Chemin | Contenu |
|---|---|
| `service.py` | Service LIVE : contrôle d'accès à la carte, lecture du fichier dans le stockage (D40), refus et erreurs du contrat, puis la chaîne d'extraction. |
| `contract/v2/` | Modèles Pydantic du contrat `ds3.v2` (`models.py`), mock (`mock.py`) et exemples générés. `contract/` (racine) : ancienne v1. |
| `intermediate.py` | Format commun `ds3.inter.v1` écrit par les deux parties : pages, lignes (`TextLine`), zones en attente. |
| `reading/pdf_natif.py` | Partie B : texte natif du PDF, lignes visuelles, arabe (formes de présentation, droite à gauche) ; ce qui n'est pas lisible devient une zone en attente (D35). |
| `reading/docx_natif.py` | Partie B : texte d'un DOCX (paragraphes, une ligne par rangée de tableau, en-têtes, zones de texte ; sans le texte supprimé en suivi des modifications), page logique, sans bbox (D45). |
| `reading/tableur_natif.py` | Partie B : XLSX (ce qu'Excel affiche : formats, dates, valeur enregistrée des formules ; sans le contenu masqué) et CSV (séparateur, UTF-8 ou Windows-1256), une ligne par rangée numérotée comme le tableur (D113). |
| `reading/ocr.py`, `reading/ocr_cache.py` | Partie A : PaddleOCR PP-OCRv5 sur les zones en attente (D41, D102-D107), détecteur limité à 1600 px (D116) ; OCR en arrière-plan avec cache (D42). |
| `reading/inventory.py` | Inventaire des pages d'un PDF (texte, image, scan). |
| `extraction/pipeline.py` | Enchaîne lecture, OCR, Gemini, vérification et normalisation. |
| `extraction/gemini_call.py` | Couche unique d'appel à Gemini 3 (`gemini-3.5-flash`) et trace de chaque appel : modèle, réglages, latence, jetons, coût estimé, jamais le texte (D115). |
| `extraction/gemini.py` | Appel à Gemini : il indique la ligne (`line_id`) et le texte brut de chaque valeur, jamais la valeur finale. |
| `extraction/grid.py` | Grille de salaires en live (D114) : Gemini localise les lignes, le code lit les échelons et les montants dans l'ordre écrit ; une catégorie incomplète n'est pas rendue. |
| `extraction/verify.py`, `normalize.py`, `assemble.py` | Vérification « citation ou silence » (D32), normalisation (dates, montants, régime 40/42/48 h, D33, D43), assemblage de la réponse. |
| `evaluation/` | Jeux de référence (fictif et réel), générateur des fiches fictives, évaluation avec Gemini, démo LIVE : voir [`evaluation/README.md`](evaluation/README.md). |
| `tests/` | Tests automatiques de DS3 (voir plus bas). |
| `../../scripts/` | Outils de la partie A sur données réelles hors dépôt : `annoter_lignes.py`, `evaluer_cer_reel.py`, `combiner_resultats_cer.py`, `controler_transcription_tradrly.py`. |
| `../../experiments/ocr_transfer_finetune/` | Expérience Transfer Learning vs Fine-Tuning de la partie A (`EXPLICATION.md`, `ANALYSE.md`, `results.md`). |

## Installation (depuis la racine du dépôt)

```powershell
python -m venv .venv
.venv\Scripts\activate                       # Linux/macOS : source .venv/bin/activate
python -m pip install -r requirements.txt    # DS3 sans OCR : PDF natifs seulement
python -m pip install -r requirements-ocr.txt  # facultatif : OCR PaddleOCR (CPU), scans et images
```

Clé Gemini : dans le fichier `.env` à la racine, jamais dans le code, un commit ou un message. Sans clé, le service
répond `erreur` réessayable, sans exception. Variables DS3 du `.env` (toutes facultatives sauf la clé) :

| Variable | Rôle |
|---|---|
| `GEMINI_API_KEY` | Clé Gemini (obligatoire pour le live) |
| `GEMINI_MODEL` | Modèle ; par défaut `gemini-3.5-flash`, un Gemini 3 stable (D115). Ne pas mettre l'alias `gemini-flash-latest` |
| `DS3_GEMINI_THINKING` | Niveau de réflexion de Gemini 3 : `minimal`, `low` (par défaut, mesuré), `medium`, `high` (D115) |
| `DS3_GEMINI_TEMPERATURE` | Température ; 0 par défaut (D115) |
| `DS3_GEMINI_RELANCE_S` | Délai sans réponse avant de doubler la requête Gemini ; 8 s par défaut (D115) |
| `DS3_TRACE_DIR` | Dossier des traces JSONL des appels Gemini, sans texte du document (D115) ; hors dépôt |
| `DS3_STORAGE_ROOT` | Stockage des documents des cartes pour le service live (D40) |
| `DS3_CACHE_DIR`, `DS3_OCR_INPROCESS` | OCR en arrière-plan avec cache, ou dans le processus pour une démonstration (D41, D42) |

OpenCV : une seule distribution, `opencv-contrib-python 4.10.0.84`, celle qu'impose PaddleOCR (#98). Si un poste a
aussi `opencv-python`, désinstaller les deux puis réinstaller `opencv-contrib-python==4.10.0.84`.

## Exécution

**Le service sur une requête** (démo fictive prête, voir [`evaluation/demo_live/LISEZMOI.md`](evaluation/demo_live/LISEZMOI.md)) :

```powershell
python -m src.document_intelligence.service src\document_intelligence\evaluation\demo_live\requete_doc-company-payslip-01.json --root src\document_intelligence\evaluation\demo_live\ds3_stockage
```

**Depuis DS1** : `DS3_HANDLER_MODE=live` et `DS3_STORAGE_ROOT=<dossier du stockage>` (sans ces variables, DS1 utilise le
mock de DS3).

**OCR** (scans et images, si `requirements-ocr.txt` est installé) :

| Variable | Effet |
|---|---|
| `DS3_CACHE_DIR=<dossier>` | Mode normal : OCR en arrière-plan, dans un processus séparé, avec cache (D42). Première question : `TIMEOUT` réessayable pendant la lecture (environ 30 à 70 s par page sur CPU), puis réponse immédiate depuis le cache. |
| `DS3_OCR_INPROCESS=1` | Démonstrations et évaluation seulement, sans `DS3_CACHE_DIR` : OCR dans le processus (D41). |
| `DS3_OCR_CHIFFRES_FT=1` et `DS3_OCR_AR_REC_DIR=<dossier>` | Expérimental, désactivé par défaut (#111) : relecture des chiffres arabes par le modèle fine-tuné (hors dépôt). |
| `DS3_OCR_COLONNES=1` | Expérimental, désactivé par défaut (D118) : une ligne par colonne et lecture colonne par colonne des blocs à deux colonnes ou des tableaux. Éteint par défaut car il sépare le libellé de paie de son montant. |

Sans OCR disponible, un PDF est lu en natif (zones image non lues, avec un avertissement) et une image est refusée
(`HORS_SCOPE`, `UNSUPPORTED_FORMAT`).

**OCR seul sur un fichier** : `python -m src.document_intelligence.reading.ocr fichier.pdf [--json sortie.json]`.

## Tests

```powershell
python -m pytest -q src/document_intelligence/tests
```

Par défaut, `tests/conftest.py` fait comme si PaddleOCR n'était ni installé ni activé (et retire `DS3_CACHE_DIR`) :
les résultats sont les mêmes sur tous les postes. Un test qui veut l'OCR passe un faux backend (`ocr_backend=...`,
D42) ou un faux moteur (`ocr_engine=...`). Le vrai PaddleOCR est testé dans `test_document_intelligence_ocr.py` et
`test_document_intelligence_ocr_golden_reel.py` (ignorés s'il n'est pas installé). Sans numpy, cv2 ou PIL, les tests
qui en ont besoin sont ignorés, jamais en erreur (#83, #88, #97).

## Résultats (détail et protocole dans `docs/DECISIONS.md`)

- Extraction avec Gemini (D36, 29/11/2026) : 10 fiches fictives, 144 champs corrects sur 150, 0 faux, 0 invention
  (dont 2 scans lus par le vrai PaddleOCR) ; 4 fiches réelles pseudonymisées, 51 sur 55, 0 faux, 0 invention.
- OCR (D106) : CER de production 12,40 % sur 150 lignes arabes réelles ; à conditions égales, pré-entraîné 12,47 %
  → fine-tuné 5,82 %.

## Confidentialité

Seuls des documents **fictifs** sont dans le dépôt. Les fiches réelles (pseudonymisées) et les lignes annotées
restent hors du dépôt ; seuls des chiffres agrégés sont partagés. Aucun document Tradrly n'est envoyé à Gemini sans
l'accord de l'encadrant (NDA).

## Performance des analyses PDF live

Les extractions Gemini réussies sont conservées en mémoire du processus pendant
5 minutes, avec un maximum de 32 entrées. Une analyse identique évite un nouvel
appel réseau ; les appels identiques simultanés partagent le même travail.
Le cache est isolé par organisation, utilisateur, rôle, carte, document et
référence de stockage, et dépend du texte complet envoyé, du type de document, du
modèle, du niveau de réflexion, de la température et de la clé configurée (D115).
Une réponse servie depuis le cache apparaît dans la trace (`cached`). Les erreurs ne sont jamais conservées. La lecture du PDF et les
vérifications des citations sont exécutées à chaque demande ; les confirmations
utilisateur et résultats DS5 ne sont pas mis en cache.

Définir `DS3_EXTRACTION_CACHE=0` pour forcer les appels Gemini pendant une
évaluation. Le premier appel reste dépendant de la latence du service distant.
Les journaux INFO de la pipeline indiquent les durées de lecture et d'extraction
sans enregistrer le contenu des documents.
