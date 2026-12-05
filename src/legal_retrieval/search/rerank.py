"""Local cross-encoder reranking of the search candidates (DS2_RERANK, default porte).

    DS2_RERANK=porte    # default: re-score top-N (default 25) and gate on DS2_RERANK_MIN (0.20)
    DS2_RERANK=ordre    # re-score top-N candidates and re-sort, keeping the D27 BM25 gate
    DS2_RERANK=off      # bypass reranking (pure Stage-1 + D27 gate)
    python -m pip install -r src/legal_retrieval/requirements-rerank.txt   # onnxruntime + transformers
    python -m src.legal_retrieval.tools.export_reranker_onnx             # local ONNX INT8 export

- The model runs on THIS machine, on CPU: cross-encoder/mmarco-mMiniLMv2-L12-H384-v1
  (multilingual, Arabic) in dynamic INT8 ONNX Runtime by default (or BAAI/bge-reranker-v2-m3
  via DS2_RERANK_MODEL), at a pinned full SHA-1 revision, read strictly offline from the local
  cache only. Nothing is sent anywhere at query time: no question, no article text.
- "ordre" only re-sorts: the abstention rule (D27, bm25.py) is applied as before.
- "porte" refuses when no candidate reaches DS2_RERANK_MIN (D27 is not applied); an
  article number asked still always answers.
- Articles longer than the model window (384 tokens) are cut into overlapping windows and
  pre-filtered lexically (BM25 overlap with the query) to at most MAX_WINDOWS_PER_DOC (3)
  windows per document; the score of an article is its best window.
- Missing runtime or missing local model while the flag is on -> RerankError. No fallback to
  a remote API, and no silent fallback to PyTorch or BM25.
- The configuration is read from the environment at EACH call (never at import), and
  onnxruntime / torch / transformers are imported only when a real model is loaded: with the
  flag off, this module imports nothing heavy.
"""

from __future__ import annotations

import math
import os
from collections import Counter
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from ..corpus.normalize import normalize_arabic
from .text import terms, without_refs

if TYPE_CHECKING:  # type hints only: never imported at run time
    from ..corpus.store import CorpusStore

MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
# full commit hash (1427fd65...): offline, the cache is looked up by this exact folder name
REVISION = "1427fd652930e4ba29e8149678df786c240d8825"
# All allowed local cross-encoder models, each pinned to a full 40-char SHA-1 revision
KNOWN_MODELS: dict[str, str] = {
    "BAAI/bge-reranker-v2-m3": "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
    "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1": "1427fd652930e4ba29e8149678df786c240d8825",
}
BACKENDS = ("onnx", "torch")
DEFAULT_BACKEND = "onnx"
DEFAULT_MODE = "porte"  # production default: local ONNX INT8 rerank + probability gate
DEFAULT_N = 25  # candidates re-scored per question (hybrid Stage-1 RRF places all found hits <= 24)
MODES = ("off", "ordre", "porte")  # porte = abstention on the rerank score instead of D27
DEFAULT_MIN = 0.20  # porte: refuse below this best probability (calibrated via validate.py)
MAX_TOKENS = 384  # window of the model on CPU (question + article part + special tokens)
STRIDE = 96  # tokens shared by two consecutive windows of a long article
MAX_WINDOWS_PER_DOC = 3  # top-K windows kept per long document via lexical pre-selection
BATCH = 16  # windows per forward pass
ONNX_FILENAME = "model_int8.onnx"


def onnx_cache_dir() -> Path:
    """Local cache folder for exported ONNX INT8 models (always outside the git repository)."""
    override = (os.environ.get("DS2_RERANK_ONNX_DIR") or "").strip()
    if override:
        return Path(override)
    return Path.home() / ".cache" / "legal_retrieval" / "onnx"


def onnx_model_path(model: str = MODEL, revision: str = REVISION) -> Path:
    """Exact local path of the quantized ONNX model for a pinned `(model, revision)`."""
    slug = model.replace("/", "--")
    return onnx_cache_dir() / f"{slug}--{revision}" / ONNX_FILENAME


class RerankError(RuntimeError):
    """The reranker is asked for (flag on) but cannot run here."""


@dataclass(frozen=True)
class Config:
    """What DS2_RERANK* say right now."""

    mode: str
    n: int
    min_score: float = DEFAULT_MIN  # only used by "porte"
    max_windows: int = MAX_WINDOWS_PER_DOC  # cap of windows scored per long document
    backend: str = DEFAULT_BACKEND  # "onnx" | "torch"
    model: str = MODEL
    revision: str = REVISION


def config() -> Config:
    """Read the flag at call time; a wrong value is an error, never a silent "off"."""
    mode = (os.environ.get("DS2_RERANK") or DEFAULT_MODE).strip().lower()
    if mode not in MODES:
        raise RerankError(f"DS2_RERANK={mode!r} inconnu (valeurs : {', '.join(MODES)})")
    raw_n = (os.environ.get("DS2_RERANK_N") or str(DEFAULT_N)).strip()
    if not raw_n.isdigit() or int(raw_n) < 1:
        raise RerankError(f"DS2_RERANK_N={raw_n!r} : un entier >= 1 est attendu")
    raw_max_w = (os.environ.get("DS2_RERANK_MAX_WINDOWS") or str(MAX_WINDOWS_PER_DOC)).strip()
    if not raw_max_w.isdigit() or int(raw_max_w) < 1:
        raise RerankError(f"DS2_RERANK_MAX_WINDOWS={raw_max_w!r} : un entier >= 1 est attendu")
    max_windows = int(raw_max_w)
    backend = (os.environ.get("DS2_RERANK_BACKEND") or DEFAULT_BACKEND).strip().lower()
    if backend not in BACKENDS:
        raise RerankError(f"DS2_RERANK_BACKEND={backend!r} inconnu (valeurs : {', '.join(BACKENDS)})")
    model = (os.environ.get("DS2_RERANK_MODEL") or MODEL).strip()
    if model not in KNOWN_MODELS:
        raise RerankError(
            f"DS2_RERANK_MODEL={model!r} inconnu ou sans révision SHA-1 épinglée "
            f"(valeurs : {', '.join(sorted(KNOWN_MODELS))})"
        )
    revision = KNOWN_MODELS[model]
    if mode != "porte":  # the threshold is read ONLY by porte: off / ordre never depend on it
        return Config(
            mode, int(raw_n), max_windows=max_windows,
            backend=backend, model=model, revision=revision,
        )
    raw_min = (os.environ.get("DS2_RERANK_MIN") or str(DEFAULT_MIN)).strip()
    try:
        min_score = float(raw_min)
    except ValueError:
        raise RerankError(f"DS2_RERANK_MIN={raw_min!r} : un nombre est attendu") from None
    if not 0.0 < min_score < 1.0:  # 0 would never refuse, 1 would always refuse
        raise RerankError(f"DS2_RERANK_MIN={raw_min!r} : une valeur dans ]0, 1[ est attendue")
    return Config(
        mode, int(raw_n), min_score, max_windows,
        backend=backend, model=model, revision=revision,
    )


def select_windows(
    question: str,
    windows: list[str],
    max_windows: int = MAX_WINDOWS_PER_DOC,
) -> list[int]:
    """Select at most `max_windows` window indices by BM25 lexical overlap with `question`.

    Short documents (`len(windows) <= max_windows`) keep all their windows.
    Ties keep the original window order so leading passages win when overlap is zero.
    """
    if max_windows < 1:
        raise ValueError("max_windows doit être >= 1")
    if len(windows) <= max_windows:
        return list(range(len(windows)))
    q_terms = terms(without_refs(question)) or terms(question)
    if not q_terms:
        q_terms = [w for w in normalize_arabic(question).split() if w]
    if not q_terms:
        return list(range(max_windows))
    q_unique = set(q_terms)
    tfs: list[Counter[str]] = []
    lengths: list[int] = []
    df: Counter[str] = Counter()
    for win in windows:
        w_terms = terms(win) or [w for w in normalize_arabic(win).split() if w]
        tf = Counter(w_terms)
        tfs.append(tf)
        lengths.append(len(w_terms))
        df.update(tf.keys() & q_unique)
    n_win = len(windows)
    avgdl = (sum(lengths) / n_win) if lengths else 1.0
    if avgdl == 0.0:
        avgdl = 1.0
    k1, b = 1.5, 0.75
    scored: list[tuple[float, int]] = []
    for idx, tf in enumerate(tfs):
        shared = q_unique & tf.keys()
        if not shared:
            scored.append((0.0, idx))
            continue
        norm = k1 * (1.0 - b + b * lengths[idx] / avgdl)
        score = 0.0
        for term in shared:
            idf = math.log(1.0 + (n_win - df[term] + 0.5) / (df[term] + 0.5))
            score += idf * tf[term] * (k1 + 1.0) / (tf[term] + norm)
        scored.append((score, idx))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [idx for _, idx in scored[:max_windows]]


def _select_encoded_windows(
    tokenizer: Any,
    question: str,
    encoded: Any,
    n_texts: int,
    max_windows: int,
) -> tuple[list[int], list[int]]:
    """Filter tokenized overflowing windows to at most `max_windows` per document."""
    owners: list[int] = list(encoded["overflow_to_sample_mapping"])
    by_doc: list[list[int]] = [[] for _ in range(n_texts)]
    for w_idx, owner in enumerate(owners):
        by_doc[owner].append(w_idx)
    kept: list[int] = []
    seq_ids_fn = getattr(encoded, "sequence_ids", None)
    for doc_windows in by_doc:
        if len(doc_windows) <= max_windows:
            kept.extend(doc_windows)
            continue
        article_token_ids: list[list[int]] = []
        for w_idx in doc_windows:
            ids = encoded["input_ids"][w_idx]
            seq_ids = seq_ids_fn(w_idx) if callable(seq_ids_fn) else None
            if seq_ids is not None:
                article_token_ids.append(
                    [tid for tid, sid in zip(ids, seq_ids, strict=True) if sid == 1]
                )
            else:
                article_token_ids.append(ids)
        window_texts = tokenizer.batch_decode(article_token_ids, skip_special_tokens=True)
        chosen = select_windows(question, window_texts, max_windows)
        kept.extend(doc_windows[i] for i in chosen)
    return kept, owners


def enabled() -> bool:
    """True when the candidates must be re-scored (any mode other than "off")."""
    return config().mode != "off"


class Scorer(Protocol):
    """Anything that scores (question, text) pairs: the local model, or a fake in tests."""

    model: str
    revision: str

    def score(self, question: str, texts: list[str]) -> list[float]:
        """One relevance logit per text (higher = more relevant), same order as `texts`."""
        ...


# tests put a fake scorer here (no torch, no model); None = the real local model
_override: Scorer | None = None


class CrossEncoder:
    """bge-reranker-v2-m3 loaded from the local cache, on CPU, in inference mode."""

    def __init__(
        self,
        model: str = MODEL,
        revision: str = REVISION,
        max_windows: int | None = None,
    ) -> None:
        self.model, self.revision = model, revision
        self._max_windows = max_windows
        self.last_windows_count = 0
        self.last_max_windows_per_doc = 0
        # set BEFORE the first import of transformers / huggingface_hub: both read these
        # at import time; local_files_only below closes the door a second time
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        try:  # lazy import: only a run with the flag on ever pays for torch
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
        except ImportError as error:
            raise RerankError("torch / transformers absents : installer "
                              "src/legal_retrieval/requirements-rerank.txt") from error
        try:
            self._tokenizer = AutoTokenizer.from_pretrained(
                model, revision=revision, local_files_only=True)
            self._model = AutoModelForSequenceClassification.from_pretrained(
                model, revision=revision, local_files_only=True).eval()
        except OSError as error:  # not in the cache: say it, never download
            raise RerankError(f"modèle {model}@{revision[:8]} absent du cache local "
                              "Hugging Face : aucun téléchargement à la requête") from error
        self._torch = torch

    def score(self, question: str, texts: list[str]) -> list[float]:
        """Best window logit of every text (long texts: top-K overlapping 512-token windows)."""
        if not texts:
            self.last_windows_count = 0
            self.last_max_windows_per_doc = 0
            return []
        max_w = self._max_windows if self._max_windows is not None else config().max_windows
        encoded = self._tokenizer(
            [question] * len(texts), texts,
            truncation="only_second",  # cut the ARTICLE, never the question
            max_length=MAX_TOKENS, stride=STRIDE,
            return_overflowing_tokens=True)  # one row per window, mapped to its text
        windows, owners = _select_encoded_windows(
            self._tokenizer, question, encoded, len(texts), max_w)
        per_doc = Counter(owners[w] for w in windows)
        self.last_windows_count = len(windows)
        self.last_max_windows_per_doc = max(per_doc.values()) if per_doc else 0
        # similar lengths in the same batch: less padding (median article ~108 tokens)
        windows.sort(key=lambda w: len(encoded["input_ids"][w]))
        best = [-math.inf] * len(texts)
        with self._torch.inference_mode():
            for start in range(0, len(windows), BATCH):
                part = windows[start:start + BATCH]
                batch = self._tokenizer.pad(
                    {"input_ids": [encoded["input_ids"][w] for w in part],
                     "attention_mask": [encoded["attention_mask"][w] for w in part]},
                    return_tensors="pt")
                logits = self._model(**batch).logits.view(-1).float().tolist()
                for window, logit in zip(part, logits, strict=True):
                    owner = owners[window]
                    best[owner] = max(best[owner], logit)  # article = its best passage
        return best


class OnnxCrossEncoder:
    """Local INT8 ONNX cross-encoder loaded strictly offline on CPU (no torch required)."""

    def __init__(
        self,
        model: str = MODEL,
        revision: str = REVISION,
        max_windows: int | None = None,
        onnx_path: Path | None = None,
    ) -> None:
        self.model, self.revision = model, revision
        self._max_windows = max_windows
        self.last_windows_count = 0
        self.last_max_windows_per_doc = 0
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        try:
            import numpy as np
            import onnxruntime as ort  # type: ignore[import-untyped]
            from transformers import AutoTokenizer
        except ImportError as error:
            raise RerankError(
                "onnxruntime / transformers absents : installer "
                "src/legal_retrieval/requirements-rerank.txt"
            ) from error
        model_file = onnx_path or onnx_model_path(model, revision)
        if not model_file.is_file():
            raise RerankError(
                f"modèle ONNX local absent ({model_file}) : lancer "
                f"python -m src.legal_retrieval.tools.export_reranker_onnx --model {model}"
            )
        try:
            self._tokenizer = AutoTokenizer.from_pretrained(
                model, revision=revision, local_files_only=True
            )
        except OSError as error:
            raise RerankError(
                f"tokenizer {model}@{revision[:8]} absent du cache local "
                "Hugging Face : aucun téléchargement à la requête"
            ) from error
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.inter_op_num_threads = 1
        try:
            self._session = ort.InferenceSession(
                str(model_file), sess_options=opts, providers=["CPUExecutionProvider"]
            )
        except Exception as error:
            raise RerankError(f"échec chargement session ONNX locale ({model_file}) : {error}") from error
        self._input_names = [inp.name for inp in self._session.get_inputs()]
        self._np = np
        self.onnx_path = model_file

    def score(self, question: str, texts: list[str]) -> list[float]:
        """Best window logit of every text via local INT8 ONNX Runtime on CPU."""
        if not texts:
            self.last_windows_count = 0
            self.last_max_windows_per_doc = 0
            return []
        max_w = self._max_windows if self._max_windows is not None else config().max_windows
        encoded = self._tokenizer(
            [question] * len(texts), texts,
            truncation="only_second",
            max_length=MAX_TOKENS, stride=STRIDE,
            return_overflowing_tokens=True,
        )
        windows, owners = _select_encoded_windows(
            self._tokenizer, question, encoded, len(texts), max_w
        )
        per_doc = Counter(owners[w] for w in windows)
        self.last_windows_count = len(windows)
        self.last_max_windows_per_doc = max(per_doc.values()) if per_doc else 0
        windows.sort(key=lambda w: len(encoded["input_ids"][w]))
        best = [-math.inf] * len(texts)
        for start in range(0, len(windows), BATCH):
            part = windows[start:start + BATCH]
            batch = self._tokenizer.pad(
                {"input_ids": [encoded["input_ids"][w] for w in part],
                 "attention_mask": [encoded["attention_mask"][w] for w in part]},
                return_tensors="np",
            )
            feed = {
                name: self._np.asarray(batch[name], dtype=self._np.int64)
                for name in self._input_names
                if name in batch
            }
            out = self._session.run(None, feed)[0]
            logits = out.reshape(-1).astype(float).tolist()
            for window, logit in zip(part, logits, strict=True):
                owner = owners[window]
                best[owner] = max(best[owner], logit)
        return best


@cache
def _local_model(
    backend: str = DEFAULT_BACKEND,
    model: str = MODEL,
    revision: str = REVISION,
) -> CrossEncoder | OnnxCrossEncoder:
    """One model per (backend, model, revision). A failed load is not cached: retried."""
    if backend == "onnx":
        return OnnxCrossEncoder(model=model, revision=revision)
    return CrossEncoder(model=model, revision=revision)


def scorer() -> Scorer:
    """The fake of the tests if one is set, else the local model."""
    if _override is not None:
        return _override
    cfg = config()
    return _local_model(cfg.backend, cfg.model, cfg.revision)


def sigmoid(logit: float) -> float:
    """Logit -> probability in [0, 1], stable for large negative logits."""
    if logit >= 0:
        return 1.0 / (1.0 + math.exp(-logit))
    z = math.exp(logit)
    return z / (1.0 + z)


_memo: dict[tuple[str, str, str, int, str, str], float] = {}  # (backend, model, rev, max_w, q, text) -> p
MEMO_MAX = 20_000  # pairs kept; beyond, the memo is emptied (a long-running service stays bounded)


def probabilities(question: str, texts: list[str]) -> list[float]:
    """Relevance probability of every text, in [0, 1].

    Memoised per (backend, model, revision, max_windows, question, text): the search and
    the measure (top_signals) ask the same pairs, the model runs once for them.
    """
    model = scorer()
    cfg = config()
    keys = [(cfg.backend, model.model, model.revision, cfg.max_windows, question, t) for t in texts]
    missing = [i for i, k in enumerate(keys) if k not in _memo]
    if missing:
        if len(_memo) + len(missing) > MEMO_MAX:
            _memo.clear()  # simple bound: the next calls recompute what they need
            missing = list(range(len(keys)))  # emptied: every pair of THIS call is recomputed
        logits = model.score(question, [texts[i] for i in missing])
        if len(logits) != len(missing):
            raise RerankError(f"{len(logits)} scores pour {len(missing)} textes")
        for i, logit in zip(missing, logits, strict=True):
            _memo[keys[i]] = sigmoid(logit)
    return [_memo[k] for k in keys]


def text_of(store: CorpusStore, group: str) -> str:
    """Text scored for an article: its newest version (one pair per article, D17 untouched)."""
    return store.find_group(group)[0]["text"]


def rerank(question: str, groups: list[str], store: CorpusStore) -> list[tuple[str, float]]:
    """(group, probability) best first; ties keep the incoming order (stable sort)."""
    probs = probabilities(question, [text_of(store, g) for g in groups])
    return sorted(zip(groups, probs, strict=True), key=lambda item: -item[1])
