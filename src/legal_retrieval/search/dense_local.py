"""Local multilingual dense retrieval for Stage-1 hybrid search (DS2_DENSE_LOCAL).

    DS2_DENSE_LOCAL=on      # hybrid Stage-1: BM25 + local dense vectors fused via RRF
    DS2_DENSE_LOCAL=off     # BM25 only (unless Gemini cache is explicitly configured)
    python -m src.legal_retrieval.tools.build_dense_index

- Runs 100% locally on CPU from the local Hugging Face cache only:
  `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `local_files_only=True`, pinned full
  40-character SHA-1 revision. No corpus text and no question ever leaves the machine.
- Pre-computed normalized float32 article vectors (`vectors.npy`) and metadata
  (`meta.json`, including corpus SHA-256) are stored outside the git repository under
  `~/.cache/legal_retrieval/dense/` (overridable via `DS2_DENSE_DIR`).
- Missing index, corpus SHA-256 mismatch, missing local model, or missing runtime while
  `DS2_DENSE_LOCAL=on` raises `DenseIndexError`: no network call and no silent fallback.
- Model and index stay cached in memory (`@cache`) so vector search runs in < 0.15 s/query
  on CPU.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from ..corpus.store import version_group
from .embeddings import fingerprint

if TYPE_CHECKING:
    from ..corpus.store import CorpusStore


@dataclass(frozen=True)
class ModelSpec:
    """Pinned local dense embedding model specification."""

    revision: str
    query_prefix: str
    passage_prefix: str
    max_length: int = 512


MODEL = "intfloat/multilingual-e5-small"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"

# Allowed local dense encoders, each pinned to a full 40-char SHA-1 revision
KNOWN_MODELS: dict[str, ModelSpec] = {
    "intfloat/multilingual-e5-small": ModelSpec(
        revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
        query_prefix="query: ",
        passage_prefix="passage: ",
        max_length=512,
    ),
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2": ModelSpec(
        revision="e8f8c211226b894fcb81acc59f3b34ba3efd5f42",
        query_prefix="",
        passage_prefix="",
        max_length=128,
    ),
}

MODES = ("off", "on")
DEFAULT_MODE = "on"
VECTORS_FILENAME = "vectors.npy"
META_FILENAME = "meta.json"
BATCH_SIZE = 32
MEMO_MAX = 4096


class DenseIndexError(RuntimeError):
    """Local dense retrieval is active but cannot run (missing/stale index or offline model)."""


@dataclass(frozen=True)
class Config:
    """Current local dense retrieval configuration read from the environment."""

    mode: str
    model: str = MODEL
    revision: str = REVISION
    query_prefix: str = "query: "
    passage_prefix: str = "passage: "
    max_length: int = 512


def dense_cache_dir() -> Path:
    """Local cache folder for pre-computed dense indices (always outside the git repo)."""
    override = (os.environ.get("DS2_DENSE_DIR") or "").strip()
    if override:
        return Path(override)
    return Path.home() / ".cache" / "legal_retrieval" / "dense"


def index_dir(model: str = MODEL, revision: str = REVISION) -> Path:
    """Exact local folder storing `vectors.npy` and `meta.json` for `(model, revision)`."""
    slug = model.replace("/", "--")
    return dense_cache_dir() / f"{slug}--{revision}"


def config() -> Config:
    """Read DS2_DENSE_* at call time; an invalid value raises DenseIndexError."""
    mode = (os.environ.get("DS2_DENSE_LOCAL") or DEFAULT_MODE).strip().lower()
    if mode not in MODES:
        raise DenseIndexError(
            f"DS2_DENSE_LOCAL={mode!r} inconnu (valeurs : {', '.join(MODES)})"
        )
    model = (os.environ.get("DS2_DENSE_MODEL") or MODEL).strip()
    if model not in KNOWN_MODELS:
        raise DenseIndexError(
            f"DS2_DENSE_MODEL={model!r} inconnu ou sans révision SHA-1 épinglée "
            f"(valeurs : {', '.join(sorted(KNOWN_MODELS))})"
        )
    spec = KNOWN_MODELS[model]
    return Config(
        mode=mode,
        model=model,
        revision=spec.revision,
        query_prefix=spec.query_prefix,
        passage_prefix=spec.passage_prefix,
        max_length=spec.max_length,
    )


def enabled() -> bool:
    """True when local dense retrieval is active."""
    return config().mode == "on"


_sha_cache: tuple[CorpusStore, str] | None = None


def corpus_sha256(store: CorpusStore) -> str:
    """SHA-256 fingerprint of the corpus, cached per loaded CorpusStore instance."""
    global _sha_cache
    if _sha_cache is None or _sha_cache[0] is not store:
        _sha_cache = (store, fingerprint(store))
    return _sha_cache[1]


class LocalEmbedder(Protocol):
    """Protocol for the offline multilingual dense encoder (or a test fake)."""

    model: str
    revision: str
    query_prefix: str
    passage_prefix: str

    def encode_passages(self, texts: list[str], batch_size: int = BATCH_SIZE) -> Any:
        """Encode corpus passages into a 2D float32 matrix of L2-normalized vectors."""
        ...

    def encode_query(self, question: str) -> Any:
        """Encode one question into a 1D float32 L2-normalized vector."""
        ...


# Tests inject a lightweight deterministic encoder here; None uses the real offline model.
_override: LocalEmbedder | None = None


class OfflineEncoder:
    """Local Hugging Face bi-encoder loaded strictly offline on CPU (mean pooling + L2 norm)."""

    def __init__(self, model: str = MODEL, revision: str | None = None) -> None:
        if model not in KNOWN_MODELS:
            raise DenseIndexError(
                f"modèle dense {model!r} inconnu ou sans révision SHA-1 épinglée"
            )
        spec = KNOWN_MODELS[model]
        self.model = model
        self.revision = revision or spec.revision
        self.query_prefix = spec.query_prefix
        self.passage_prefix = spec.passage_prefix
        self.max_length = spec.max_length

        # Enforce offline mode BEFORE importing transformers / huggingface_hub
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        try:
            import numpy as np
            import torch
            import torch.nn.functional as F
            from transformers import AutoModel, AutoTokenizer
        except ImportError as error:
            raise DenseIndexError(
                "torch / transformers / numpy absents : installer "
                "src/legal_retrieval/requirements-rerank.txt"
            ) from error

        try:
            self._tokenizer = AutoTokenizer.from_pretrained(
                self.model, revision=self.revision, local_files_only=True
            )
            self._model = AutoModel.from_pretrained(
                self.model, revision=self.revision, local_files_only=True
            ).eval()
        except OSError as error:
            raise DenseIndexError(
                f"modèle dense {self.model}@{self.revision[:8]} absent du cache local "
                "Hugging Face : aucun téléchargement à la requête"
            ) from error

        self._np = np
        self._torch = torch
        self._F = F

    def _encode(self, texts: list[str], prefix: str, batch_size: int) -> Any:
        if not texts:
            return self._np.empty((0, 0), dtype=self._np.float32)
        prefixed = [f"{prefix}{t}" if prefix else t for t in texts]
        order = sorted(range(len(prefixed)), key=lambda i: len(prefixed[i]))
        ordered_texts = [prefixed[i] for i in order]
        chunks: list[Any] = []
        with self._torch.inference_mode():
            for start in range(0, len(ordered_texts), batch_size):
                batch_texts = ordered_texts[start : start + batch_size]
                encoded = self._tokenizer(
                    batch_texts,
                    padding=True,
                    truncation=True,
                    max_length=self.max_length,
                    return_tensors="pt",
                )
                outputs = self._model(**encoded)
                mask = encoded["attention_mask"].unsqueeze(-1).type_as(outputs.last_hidden_state)
                summed = (outputs.last_hidden_state * mask).sum(dim=1)
                counts = mask.sum(dim=1).clamp(min=1e-9)
                pooled = self._F.normalize(summed / counts, p=2, dim=1)
                chunks.append(pooled.cpu().numpy().astype(self._np.float32, copy=False))
        stacked = self._np.vstack(chunks)
        restored = self._np.empty_like(stacked)
        for sorted_pos, orig_idx in enumerate(order):
            restored[orig_idx] = stacked[sorted_pos]
        return restored

    def encode_passages(self, texts: list[str], batch_size: int = BATCH_SIZE) -> Any:
        """Encode passages with the model's required passage prefix."""
        return self._encode(texts, self.passage_prefix, batch_size=batch_size)

    def encode_query(self, question: str) -> Any:
        """Encode one query with the model's required query prefix."""
        return self._encode([question], self.query_prefix, batch_size=1)[0]


@cache
def _local_embedder(model: str = MODEL, revision: str = REVISION) -> OfflineEncoder:
    """Keep the offline encoder loaded in memory (one instance per model/revision)."""
    return OfflineEncoder(model=model, revision=revision)


def embedder() -> LocalEmbedder:
    """Test override if set, otherwise the cached local offline encoder."""
    if _override is not None:
        return _override
    cfg = config()
    return _local_embedder(cfg.model, cfg.revision)


def _normalize_rows(np_mod: Any, matrix: Any) -> Any:
    arr = np_mod.asarray(matrix, dtype=np_mod.float32)
    if arr.ndim != 2:
        raise DenseIndexError(f"matrice de vecteurs invalide (ndim={arr.ndim}, attendu 2)")
    norms = np_mod.linalg.norm(arr, axis=1, keepdims=True)
    norms = np_mod.where(norms > 0.0, norms, 1.0)
    return np_mod.ascontiguousarray(arr / norms, dtype=np_mod.float32)


def _normalize_vec(np_mod: Any, vector: Any) -> Any:
    arr = np_mod.asarray(vector, dtype=np_mod.float32).reshape(-1)
    norm = float(np_mod.linalg.norm(arr))
    if norm > 0.0:
        arr = arr / norm
    return np_mod.ascontiguousarray(arr, dtype=np_mod.float32)


@dataclass
class LocalDenseIndex:
    """In-memory normalized dense matrix and article group mapping."""

    model: str
    revision: str
    corpus_sha256: str
    article_ids: list[str]
    groups: list[str]
    vectors: Any  # 2D float32 numpy ndarray of shape (n_articles, dim)


def build_index(
    store: CorpusStore,
    enc: LocalEmbedder | None = None,
    *,
    output_dir: Path | None = None,
    batch_size: int = BATCH_SIZE,
) -> Path:
    """Pre-compute normalized article vectors (.npy) + corpus SHA-256 metadata (.json)."""
    try:
        import numpy as np
    except ImportError as error:
        raise DenseIndexError("numpy absent : impossible de construire l'index dense local") from error

    active_enc = enc if enc is not None else embedder()
    articles = [
        article
        for group in sorted(store.groups)
        for article in sorted(store.groups[group], key=lambda a: a["article_id"])
    ]
    if not articles:
        raise DenseIndexError("corpus vide : impossible de construire l'index dense local")

    raw_vectors = active_enc.encode_passages([a["text"] for a in articles], batch_size=batch_size)
    vectors = _normalize_rows(np, raw_vectors)
    if vectors.shape[0] != len(articles):
        raise DenseIndexError(
            f"{vectors.shape[0]} vecteurs produits pour {len(articles)} articles"
        )

    target = output_dir or index_dir(active_enc.model, active_enc.revision)
    target.mkdir(parents=True, exist_ok=True)
    vec_path = target / VECTORS_FILENAME
    meta_path = target / META_FILENAME

    article_ids = [a["article_id"] for a in articles]
    groups = [version_group(aid) for aid in article_ids]
    sha = corpus_sha256(store)
    spec = KNOWN_MODELS.get(active_enc.model)
    max_length = spec.max_length if spec is not None else 512

    np.save(vec_path, vectors)
    meta = {
        "model": active_enc.model,
        "revision": active_enc.revision,
        "dimension": int(vectors.shape[1]),
        "n_articles": len(articles),
        "corpus_sha256": sha,
        "query_prefix": active_enc.query_prefix,
        "passage_prefix": active_enc.passage_prefix,
        "max_length": max_length,
        "article_ids": article_ids,
        "groups": groups,
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    _load_cached_index.cache_clear()
    return target


@cache
def _load_cached_index(
    target: Path,
    meta_mtime_ns: int,
    vec_mtime_ns: int,
    expected_sha256: str,
    expected_model: str,
    expected_revision: str,
) -> LocalDenseIndex:
    del meta_mtime_ns, vec_mtime_ns  # cache invalidation keys only
    try:
        import numpy as np
    except ImportError as error:
        raise DenseIndexError("numpy absent : impossible de lire l'index dense local") from error

    meta_path = target / META_FILENAME
    vec_path = target / VECTORS_FILENAME
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise DenseIndexError(
            f"métadonnées d'index dense local illisibles ({meta_path}) : {error}"
        ) from error

    stored_model = meta.get("model")
    stored_rev = meta.get("revision")
    if stored_model != expected_model or stored_rev != expected_revision:
        raise DenseIndexError(
            f"index dense local incompatible ({stored_model}@{str(stored_rev)[:8]} "
            f"!= {expected_model}@{expected_revision[:8]}) : relancer "
            "python -m src.legal_retrieval.tools.build_dense_index"
        )

    stored_sha = meta.get("corpus_sha256")
    if stored_sha != expected_sha256:
        raise DenseIndexError(
            f"index dense local obsolète : SHA-256 du corpus différent "
            f"({str(stored_sha)[:12]} != {expected_sha256[:12]}). Relancer "
            "python -m src.legal_retrieval.tools.build_dense_index"
        )

    groups = meta.get("groups")
    article_ids = meta.get("article_ids")
    if not isinstance(groups, list) or not isinstance(article_ids, list) or len(groups) != len(article_ids):
        raise DenseIndexError(f"métadonnées d'index dense local invalides ({meta_path})")

    try:
        vectors = np.load(vec_path, allow_pickle=False)
    except Exception as error:
        raise DenseIndexError(f"vecteurs d'index dense local illisibles ({vec_path}) : {error}") from error

    vectors = np.ascontiguousarray(vectors, dtype=np.float32)
    if vectors.ndim != 2 or vectors.shape[0] != len(groups):
        raise DenseIndexError(
            f"dimensions incohérentes de l'index dense local ({vectors.shape} vs {len(groups)} articles)"
        )

    return LocalDenseIndex(
        model=expected_model,
        revision=expected_revision,
        corpus_sha256=expected_sha256,
        article_ids=list(article_ids),
        groups=list(groups),
        vectors=vectors,
    )


def _active_model_revision() -> tuple[str, str]:
    if _override is not None:
        return _override.model, _override.revision
    cfg = config()
    return cfg.model, cfg.revision


def load_index(store: CorpusStore) -> LocalDenseIndex:
    """Load and validate the local dense index for `store`; raise DenseIndexError if absent/stale."""
    model, revision = _active_model_revision()
    target = index_dir(model, revision)
    meta_path = target / META_FILENAME
    vec_path = target / VECTORS_FILENAME
    if not meta_path.is_file() or not vec_path.is_file():
        raise DenseIndexError(
            f"index dense local absent ({target}) : lancer "
            f"python -m src.legal_retrieval.tools.build_dense_index --model {model}"
        )
    return _load_cached_index(
        target,
        meta_path.stat().st_mtime_ns,
        vec_path.stat().st_mtime_ns,
        corpus_sha256(store),
        model,
        revision,
    )


_query_memo: dict[tuple[str, str, str], Any] = {}


def clear_caches() -> None:
    """Clear in-memory model, index, SHA-256 and query-vector caches (used by tests)."""
    global _sha_cache
    _sha_cache = None
    _query_memo.clear()
    _local_embedder.cache_clear()
    _load_cached_index.cache_clear()


def dense_scores(question: str, store: CorpusStore, allowed: set[str]) -> dict[str, float]:
    """Cosine similarity between `question` and every allowed article group (max over versions).

    Always validates the local index and encoder first so a missing or stale index raises
    `DenseIndexError` immediately with no silent fallback.
    """
    index = load_index(store)
    enc = embedder()
    cleaned = question.strip()
    if not cleaned or not allowed or not index.groups:
        return {}

    try:
        import numpy as np
    except ImportError as error:
        raise DenseIndexError("numpy absent : impossible de scorer les vecteurs locaux") from error

    key = (enc.model, enc.revision, cleaned)
    q_vec = _query_memo.get(key)
    if q_vec is None:
        if len(_query_memo) >= MEMO_MAX:
            _query_memo.clear()
        q_vec = _normalize_vec(np, enc.encode_query(cleaned))
        _query_memo[key] = q_vec

    if q_vec.shape[0] != index.vectors.shape[1]:
        raise DenseIndexError(
            f"dimension de requête incompatible ({q_vec.shape[0]} != {index.vectors.shape[1]})"
        )

    sims: list[float] = (index.vectors @ q_vec).tolist()
    best: dict[str, float] = {}
    for group, cosine in zip(index.groups, sims, strict=True):
        if group in allowed:
            prev = best.get(group)
            if prev is None or cosine > prev:
                best[group] = cosine
    return best
