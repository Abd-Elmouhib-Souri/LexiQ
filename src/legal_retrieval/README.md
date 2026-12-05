# DS2 — Legal Knowledge & Retrieval (`src/legal_retrieval/`)

- **Owner** : Abd Mouhib Souri
- **Catégorie** : Foundation
- **Branche** : `DS2_Legal_Retrieval_Track`

## Responsabilité

Corpus juridique structuré (57 sources, 3 743 documents dont 3 487 citables), graphe juridique (`legal_graph.json`), recherche hybride 100 % locale (BM25 + dense multilingue par fusion RRF + reranking cross-encoder ONNX INT8 avec porte d'abstention) et contrat versionné `legal_retrieval.v0` (CLI & API HTTP).

**Confidentialité & Citation ou Silence** : aucun texte du corpus juridique ni aucune question ne quitte la machine à l'exécution (`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, révisions SHA-1 épinglées). Toute réponse factuelle est sourcée (`status: "ok"`), sinon refus explicite (`status: "refus"`, code `SOURCE_MANQUANTE`, messages FR + AR).

## Vérification complète en 1 commande depuis zéro

Depuis la racine du dépôt (dans votre environnement virtuel `.venv`, Bash ou PowerShell 7+) :

```bash
python -m pip install -r src/legal_retrieval/requirements.txt -r src/legal_retrieval/requirements-dev.txt && ruff check src/legal_retrieval && mypy src/legal_retrieval && python -m pytest src/legal_retrieval src/orchestrator/tests/test_legal_retrieval_adapter.py src/orchestrator/tests/test_sector_migration.py
```

En PowerShell 5.1 (sans `&&`) :

```powershell
$ErrorActionPreference = "Stop"; python -m pip install -r src/legal_retrieval/requirements.txt -r src/legal_retrieval/requirements-dev.txt; ruff check src/legal_retrieval; mypy src/legal_retrieval; python -m pytest src/legal_retrieval src/orchestrator/tests/test_legal_retrieval_adapter.py src/orchestrator/tests/test_sector_migration.py
```

Les tests unitaires isolent automatiquement `DS2_RERANK=off` et `DS2_DENSE_LOCAL=off` (`tests/conftest.py`) : ils tournent sans cache modèle ni accès réseau.

## Architecture du module

| Sous-paquet | Contenu |
|---|---|
| `corpus/` | Ingestion de l'archive (`ingest_archive.py`), normalisation arabe (`normalize.py`), modèles (`models.py`), chargement du corpus (`store.py`). |
| `search/` | Stage-1 hybride local BM25 (`bm25.py`) + embeddings denses locaux (`dense_local.py`, RRF) et Stage-2 cross-encoder ONNX INT8 (`rerank.py`). |
| `graph/` | Construction déterministe (`build.py`), extraction des références (`references.py`) et interrogation (`query.py`) de `legal_graph.json`. |
| `contract/` | Validation JSON Schema (`handler.py`), récupération d'articles (`get_article.py`), filtrage temporel (`temporal.py`), vocabulaire secteurs (`vocabulary.py`), `cli.py`, `api.py`. |
| `evaluation/` | Golden set (`golden_set_retrieval.v0.json`), métriques et porte de régression §8.4 (`metrics.py`), validation du seuil (`validate.py`), recherche de candidats (`find_candidates.py`), résultats (`results/`). |
| `tools/` | Export ONNX INT8 (`export_reranker_onnx.py`), construction de l'index dense local (`build_dense_index.py`) et utilitaires de diagnostic. |
| `tests/` | Suite de tests unitaires, contractuels et anti-dérive (≥ 80 % de couverture par sous-paquet). |

## Caches locaux hors ligne (exécution live par défaut)

Le pipeline de production par défaut combine le Stage-1 hybride local (`DS2_DENSE_LOCAL=on`) et le reranker cross-encoder ONNX INT8 en mode porte (`DS2_RERANK=porte`). Les artefacts binaires sont stockés **hors dépôt** (`~/.cache/legal_retrieval/`) et lus strictement hors ligne (`local_files_only=True`) ; aucun repli silencieux n'a lieu si un cache manque.

```bash
# 1. Dépendances CPU pour l'inférence locale (PyTorch CPU, Transformers, ONNX Runtime)
python -m pip install -r src/legal_retrieval/requirements-rerank.txt

# 2. Export dynamique INT8 du cross-encoder depuis le cache Hugging Face local
python -m src.legal_retrieval.tools.export_reranker_onnx

# 3. Pré-calcul de l'index dense local (vectors.npy + meta.json lié au SHA-256 du corpus)
python -m src.legal_retrieval.tools.build_dense_index
```

### Variables d'environnement

Voir également `.env.example` à la racine du dépôt.

| Variable | Défaut | Rôle |
|---|---|---|
| `DS2_DENSE_LOCAL` | `on` | Active (`on`) ou désactive (`off`) le Stage-1 dense local (`intfloat/multilingual-e5-small`, fusion RRF avec BM25). |
| `DS2_RERANK` | `porte` | Mode du reranker cross-encoder local : `porte` (re-score + porte d'abstention), `ordre` (re-score seul) ou `off`. |
| `DS2_RERANK_N` | `25` | Nombre de candidats Stage-1 réévalués par le cross-encoder (`>= 1`). |
| `DS2_RERANK_MIN` | `0.20` | Seuil minimal de probabilité en mode `DS2_RERANK=porte` (dans `]0, 1[`). |
| `DS2_RERANK_MAX_WINDOWS` | `3` | Plafond de fenêtres glissantes scorées par article long (`>= 1`). |
| `DS2_RERANK_BACKEND` | `onnx` | Backend d'inférence locale : `onnx` (INT8 CPU, défaut) ou `torch`. |
| `DS2_DENSE_DIR` | `~/.cache/legal_retrieval/dense` | Dossier cache hors dépôt de l'index dense local. |
| `DS2_RERANK_ONNX_DIR` | `~/.cache/legal_retrieval/onnx` | Dossier cache hors dépôt des modèles ONNX INT8 exportés. |
| `DS2_CORPUS_DIR` | `data/processed/legal_corpus` | Dossier du corpus ingéré et du graphe juridique. |
| `DS2_ARCHIVE_JSON` | *(vide)* | Dossier `json/` de l'archive confidentielle hors dépôt (active le test anti-dérive). |
| `HF_HUB_OFFLINE` / `TRANSFORMERS_OFFLINE` | `1` | Interdit tout appel réseau vers Hugging Face à l'exécution. |

## Évaluation, porte de régression (§8.4) et validation de seuil

### Mesure live et contrôle de régression automatique

```bash
# Mesure complète sans écriture + comparaison au dernier baseline hybride pertinent
python -m src.legal_retrieval.evaluation.metrics --no-save --check-regression

# Comparaison contre un fichier baseline explicite
python -m src.legal_retrieval.evaluation.metrics --no-save --baseline src/legal_retrieval/evaluation/results/2026-12-03-hybride-rerank-porte-n25-min0.2.json
```

La porte de régression compare la mesure courante au baseline (priorité au dernier run `*-hybride-rerank-porte-*.json`) sur :
- `core.recall_at_10` (cible ≥ 88 % ; toute baisse = régression)
- `core.mrr` (toute baisse = régression)
- `hors_perimetre.abstention_rate` (cible ≥ 85 % ; toute baisse = régression)
- `temporal_accuracy.accuracy` (comparée dès que `n > 0` dans les deux runs ; toute baisse = régression)
- `latency.latency_p95_s` (hausse > +20 % par rapport au baseline ou dépassement > 4,0 s = régression)

Verdict affiché sous forme de tableau `Métrique | Baseline | Courant | Delta | Statut` :
- `0` régression → code de sortie `0` (`OK`)
- `1` régression isolée → avertissement, code de sortie `0`
- `>= 2` régressions → blocage avec code de sortie **`1`** (`ÉCHEC`, règle §8.4)

### Validation calibration / test du seuil `DS2_RERANK_MIN`

```bash
python -m src.legal_retrieval.evaluation.validate src/legal_retrieval/evaluation/results/2026-12-03-hybride-rerank-porte-n25-min0.2.json --seeds 20
```

Exécution en lecture seule sur un fichier résultat `--rerank porte` (aucun modèle relancé, aucun texte affiché).

## Interfaces contrat (`legal_retrieval.v0`)

```bash
python -m src.legal_retrieval.contract.cli --demo               # requête de démonstration (stdout UTF-8)
python -m src.legal_retrieval.contract.cli requete.json         # requête depuis fichier JSON (ou stdin)
uvicorn src.legal_retrieval.contract.api:app --port 8002        # API HTTP (POST /legal/search)
```

- Schémas : `data/mock_cards/schemas/legal_retrieval_search_{request,response}.v0.schema.json`
- Documentation du contrat : `docs/CONTRACT_LEGAL_RETRIEVAL.md`

## Runbook complet de mise à jour du corpus

À exécuter dans l'ordre exact lors de toute nouvelle livraison d'archive juridique :

1. **Ingérer la nouvelle archive** (génère `legal_articles.jsonl`, `legal_sources.json`, `avenants.json` dans `data/processed/legal_corpus/`) :
   ```bash
   python -m src.legal_retrieval.corpus.ingest_archive --archive "<chemin_archive>/json"
   ```
2. **Vérifier et mettre à jour les empreintes SHA-256 LF figées du corpus** :
   - Mettre à jour `_FROZEN_LF_SHA256` et les compteurs de référence (`test_committed_corpus_is_the_reference_size`, `test_modified_articles_dated_at_signature_stay_at_13`) dans `src/legal_retrieval/tests/test_legal_corpus_committed.py`.
   - Vérifier la reproductibilité exacte avec `DS2_ARCHIVE_JSON="<chemin_archive>/json" python -m pytest src/legal_retrieval/tests/test_legal_corpus_committed.py`.
3. **Reconstruire le graphe juridique déterministe** (`data/processed/legal_corpus/legal_graph.json`) :
   ```bash
   python -m src.legal_retrieval.graph.build
   ```
4. **Mettre à jour l'empreinte SHA-256 LF figée du graphe** :
   - Mettre à jour `_FROZEN_GRAPH_LF_SHA256` et les compteurs nœuds/arêtes dans `src/legal_retrieval/tests/test_legal_corpus_committed.py`, puis relancer `python -m pytest src/legal_retrieval/tests/test_legal_corpus_committed.py`.
5. **Reconstruire l'index dense local hors ligne** (obligatoire : l'ancien index est automatiquement invalidé par le changement de `corpus_sha256`) :
   ```bash
   python -m src.legal_retrieval.tools.build_dense_index
   ```
6. **Valider qualité, tests et porte de régression avant tout commit** :
   ```bash
   ruff check src/legal_retrieval && mypy src/legal_retrieval && python -m pytest src/legal_retrieval src/orchestrator/tests/test_legal_retrieval_adapter.py src/orchestrator/tests/test_sector_migration.py && python -m src.legal_retrieval.evaluation.metrics --check-regression
   ```
   En cas d'amélioration validée, conserver le nouveau fichier daté dans `src/legal_retrieval/evaluation/results/` et mettre à jour les empreintes + résultats dans le même commit.
