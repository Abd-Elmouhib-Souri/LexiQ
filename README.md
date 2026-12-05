# LexiQ — Bilingual (Arabic / French) Legal Q&A Assistant

Ask a labor-law question in Arabic or French and get the right legal article back — reliably, or an honest refusal when the question is out of scope. A retrieval-augmented search assistant over Tunisian labor law; a 6-member team project (ESPRIM × Tradrly, roles DS1–DS5, DS3 shared), internally named "9anoun AI" (قانون, Arabic for "law").

> **Note on this repository.** This is a public, *code-only* copy for portfolio purposes. The legal corpus, raw conventions, real documents and evaluation sets are **confidential (Tradrly property)** and are **not** included. Tests that depend on that private data will not run here.

---

## What it does

- Takes a labor-law question in **Arabic or French** and returns the **relevant legal article(s)** with a verifiable source.
- Applies a **"citation or silence"** principle: every factual answer carries its source, otherwise the system **explicitly refuses** rather than guessing.
- Runs the retrieval stack **fully offline, on CPU** — nothing from the confidential corpus ever leaves the machine.

## Architecture

A loosely-coupled pipeline of specialized agents, exchanging versioned JSON messages (JSON Schema, contract-first):

```mermaid
flowchart LR
  Q["User question<br/>(AR / FR)"] --> O["DS1 — Orchestrator<br/>intent, routing, state"]
  DOC["Documents<br/>(PDF / DOCX / XLSX)"] --> DI["DS3 — Document Intelligence<br/>OCR, extraction"]
  DI --> O
  O --> R["DS2 — Legal Retrieval<br/>BM25 + dense + reranker"]
  R --> LAW["DS4 — Lawyer validation"]
  R --> ACC["DS5 — Accounting / Payroll"]
  LAW --> ANS["Answer with citation<br/>or explicit refusal"]
  ACC --> ANS
```

| Role | Module | Responsibility |
|---|---|---|
| **DS1** | `src/orchestrator/` | Orchestration, planner, state machine, intent & entity understanding, routing |
| **DS2** *(my role)* | `src/legal_retrieval/` | Legal knowledge graph, hybrid retrieval, reranking, abstention |
| **DS3** | `src/document_intelligence/` | File processing, OCR, table & clause extraction, confidence scoring |
| **DS4** | `src/track_a_legal/` | Case analysis, evidence mapping, legal drafting & validation |
| **DS5** | `src/track_b_accounting/` | Deterministic payroll/accounting calculation & financial validation |

## Tech stack (whole project)

- **RAG & Information Retrieval** — BM25 (from scratch), dense retrieval (`multilingual-e5-small`), Reciprocal Rank Fusion (RRF), cross-encoder reranking, out-of-scope abstention gating, temporal filtering, legal knowledge graph
- **NLP** — rule-based Arabic normalization, bilingual AR/FR, Arabizi-aware processing, bilingual sector entity resolution
- **LLM** — Google Gemini (document extraction), structured output, prompt-injection guarding
- **OCR & Document Intelligence** — CRAFT text detection (EasyOCR), TrOCR, table & grid extraction, native DOCX/XLSX parsing, confidence scoring
- **Model optimization / MLOps** — ONNX Runtime, **INT8 quantization**, offline / air-gapped CPU inference, pinned model revisions, SHA-256 corpus versioning
- **Backend & contracts** — FastAPI, Pydantic, JSON Schema (draft 2020-12, contract-first), typed refusals
- **Deterministic engines** — payroll/accounting calculation, rule-based legal reasoning & validation
- **Quality** — pytest, ruff, mypy, frozen non-regression harness
- **Languages** — Python, JavaScript / TypeScript, HTML / CSS

## Data preparation & pipeline

The legal knowledge base is built from raw sectoral conventions through a reproducible pipeline:

- **Ingestion** — raw conventions (PDF) → OCR → **structured legal articles** (JSONL), each with a stable `id`, `text`, `effective_from` date and `source`.
- **Versioning** — per-article version aggregation; **SHA-256** corpus fingerprinting with pinned sources, so the index is rebuilt only when the data actually changes.
- **Legal knowledge graph** — built from cross-references between articles (4,637 nodes / 5,977 edges), enabling sub-millisecond related-article lookup.
- **Dense index** — `multilingual-e5-small` embeddings precomputed and cached (SHA-256-invalidated).
- **Sector vocabulary** — bilingual AR/FR sector & alias resolution data (54 sectors, 254 aliases, ambiguity rules).
- **Document golden sets** (DS3) — synthetic contracts / invoices / grids for OCR & extraction evaluation.

*DS2 ownership: corpus registry & versioning, article structuring, graph construction, dense-index build. OCR ingestion of raw documents is shared with DS3.*

## Models

The models below are **pre-trained and used for inference** — there is **no fine-tuning in the retrieval or production pipeline**. (An exploratory OCR transfer-learning experiment, on synthetic data, lives under `experiments/`.) The reranker is additionally exported to **ONNX and quantized to INT8** for fast, fully offline CPU inference.

| Model | Type | Use | Notes |
|---|---|---|---|
| `mmarco-mMiniLMv2-L12` | Cross-encoder | Reranking (DS2) | ONNX INT8, offline CPU |
| `multilingual-e5-small` | Bi-encoder | Dense retrieval (DS2) | local embeddings, RRF fusion |
| TrOCR | Vision encoder-decoder | OCR reading (DS3) | inference |
| CRAFT (EasyOCR) | Text detector | OCR detection (DS3) | detection only |
| Google Gemini | LLM (API) | Document extraction (DS3) | structured output |

## My contribution — DS2 (Legal Knowledge & Retrieval)

Module: [`src/legal_retrieval/`](src/legal_retrieval/)

- **Hybrid retrieval** — BM25 written from scratch (inverted index, IDF, per-version aggregation) + **local dense** retrieval (`multilingual-e5-small`), fused via **RRF (k=60)**.
- **Cross-encoder reranker** (`mmarco-mMiniLMv2-L12`) exported to **ONNX INT8** → ~1.1 s/question on CPU, **fully offline**.
- **LLM-free abstention gate** (answers in scope, refuses out-of-scope), **temporal filtering** by reference date, and a **legal knowledge graph** (4,637 nodes / 5,977 edges, sub-millisecond lookup).
- **Evaluation discipline** — calibration/test threshold validation (threshold chosen on calibration only, measured on held-out test), frozen non-regression snapshot.
- **Measured results** (internal evaluation, n = 17): **Recall@10 = 94.1 %**, **MRR = 0.72**; out-of-scope **abstention 8/8** on an internal control set. ~1.1 s/question on CPU.
- **Quality** — 798 tests on the module, `mypy` clean (75 files), `ruff` clean on the package.

## Getting started

```
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/macOS: source .venv/bin/activate)
python -m pip install -r requirements.txt
```

Run a role's tests from the repo root, e.g.:

```
python -m pytest -q src/legal_retrieval/tests
```

> Because the confidential corpus and evaluation data are not included, tests and scripts that read private data will fail here by design.

## Confidentiality & authorship

- Team project (ESPRIM × Tradrly). The confidential corpus, raw conventions, real documents and evaluation sets have been removed from this public copy; the full team architecture README is kept at [`docs/README_9anoun.md`](docs/README_9anoun.md).
- Technical decisions are logged in [`docs/DECISIONS.md`](docs/DECISIONS.md) (verbatim convention citations redacted as confidential).
