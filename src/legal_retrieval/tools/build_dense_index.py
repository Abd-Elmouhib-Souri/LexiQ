"""CLI to pre-compute the local offline dense index for the legal corpus.

    python -m src.legal_retrieval.tools.build_dense_index
    python -m src.legal_retrieval.tools.build_dense_index --model intfloat/multilingual-e5-small

Reads the local corpus (`DS2_CORPUS_DIR` or `data/processed/legal_corpus`) and loads the
pinned multilingual embedding model strictly offline from the local Hugging Face cache
(`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `local_files_only=True`).
Writes normalized float32 vectors (`vectors.npy`) and corpus SHA-256 metadata (`meta.json`)
outside the git repository under `~/.cache/legal_retrieval/dense/` (or `DS2_DENSE_DIR`).
No article text is printed or sent outside the machine.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from ..corpus.store import load_store
from ..search.dense_local import (
    BATCH_SIZE,
    KNOWN_MODELS,
    META_FILENAME,
    MODEL,
    VECTORS_FILENAME,
    OfflineEncoder,
    build_index,
)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Construit l'index dense local (100 % hors ligne) du corpus juridique DS2"
    )
    parser.add_argument(
        "--model",
        default=MODEL,
        choices=sorted(KNOWN_MODELS),
        help=f"modèle local d'embeddings épinglé (défaut {MODEL})",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=BATCH_SIZE,
        help=f"taille de lot CPU pour l'encodage des articles (défaut {BATCH_SIZE})",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="dossier de sortie optionnel (défaut ~/.cache/legal_retrieval/dense/<slug>--<rev>)",
    )
    args = parser.parse_args(argv)
    if args.batch_size < 1:
        raise SystemExit("--batch-size doit être >= 1")

    store = load_store()
    if store is None:
        raise SystemExit(
            "Corpus absent : lancer python -m src.legal_retrieval.corpus.ingest_sections"
        )

    t0 = time.perf_counter()
    spec = KNOWN_MODELS[args.model]
    encoder = OfflineEncoder(model=args.model, revision=spec.revision)
    target = build_index(
        store,
        encoder,
        output_dir=args.output_dir,
        batch_size=args.batch_size,
    )
    elapsed = time.perf_counter() - t0

    meta = json.loads((target / META_FILENAME).read_text(encoding="utf-8"))
    size_mb = (target / VECTORS_FILENAME).stat().st_size / (1024 * 1024)
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(
        f"Index dense local généré : {meta['n_articles']} articles, dim={meta['dimension']}, "
        f"modèle={meta['model']}@{meta['revision'][:8]}, "
        f"corpus_sha256={meta['corpus_sha256'][:12]}, "
        f"taille={size_mb:.2f} Mo, durée={elapsed:.1f} s"
    )
    print(f"-> {target}")


if __name__ == "__main__":
    main()
