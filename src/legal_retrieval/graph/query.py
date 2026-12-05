"""Questions asked to the legal graph (Sprint 3 demo, D24).

    python -m src.legal_retrieval.graph.query --sector banques
    python -m src.legal_retrieval.graph.query --article CCS-BTP-ART-39

`texts_for_sector` answers the Sprint 3 deliverable: "all the texts that apply
to the banking sector" = its sectoral convention + the texts for every sector.
`related` gives the neighbours of an article (future `related` field of search).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from functools import cache
from pathlib import Path
from typing import Any

from ..corpus.store import DEFAULT_CORPUS_DIR, corpus_dir
from .build import GRAPH_FILE

MAX_RELATED = 20
_DEFAULT_CORPUS_RESOLVED = DEFAULT_CORPUS_DIR.resolve()


@cache
def _load_cached(path: Path, mtime: float) -> dict[str, Any]:
    """Read and parse legal_graph.json once per (path, mtime)."""
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def load_graph(folder: Path | None = None) -> dict[str, Any]:
    target = (folder or corpus_dir()).resolve() / GRAPH_FILE
    return _load_cached(target, target.stat().st_mtime)


@cache
def _related_index(path: Path, mtime: float) -> dict[str, tuple[str, ...]]:
    """Precompute O(1) ordered neighbour tuples per article version_group.

    Priority order:
      1. Internal corpus articles cited by this article (CITE -> ARTICLE:*)
      2. Internal corpus articles citing this article (ARTICLE:* -> CITE)
      3. External texts cited by this article (CITE -> EXTERNAL:*)
      4. Avenants mentioned by or repealing this article (AVENANT:*)
    """
    graph = _load_cached(path, mtime)
    out_articles: dict[str, set[str]] = {}
    in_articles: dict[str, set[str]] = {}
    out_externals: dict[str, set[str]] = {}
    avenants: dict[str, set[str]] = {}

    for edge in graph.get("edges", ()):
        etype = edge["type"]
        src = edge["from"]
        dst = edge["to"]
        if etype == "CITE" and src.startswith("ARTICLE:"):
            src_group = src.removeprefix("ARTICLE:")
            if dst.startswith("ARTICLE:"):
                dst_group = dst.removeprefix("ARTICLE:")
                if dst_group != src_group:
                    out_articles.setdefault(src_group, set()).add(dst_group)
                    in_articles.setdefault(dst_group, set()).add(src_group)
            elif dst.startswith("EXTERNAL:"):
                out_externals.setdefault(src_group, set()).add(dst)
        elif etype == "MENTIONNE_AVENANT" and src.startswith("ARTICLE:"):
            avenants.setdefault(src.removeprefix("ARTICLE:"), set()).add(dst)
        elif etype == "ABROGE" and dst.startswith("ARTICLE:"):
            avenants.setdefault(dst.removeprefix("ARTICLE:"), set()).add(src)

    all_groups = set(out_articles) | set(in_articles) | set(out_externals) | set(avenants)
    index: dict[str, tuple[str, ...]] = {}
    for group in all_groups:
        ordered: list[str] = []
        seen: set[str] = set()
        for bucket in (
            sorted(out_articles.get(group, ())),
            sorted(in_articles.get(group, ())),
            sorted(out_externals.get(group, ())),
            sorted(avenants.get(group, ())),
        ):
            for item in bucket:
                if item not in seen:
                    seen.add(item)
                    ordered.append(item)
        index[group] = tuple(ordered)
    return index


def related_ids(
    article: str,
    folder: Path | None = None,
    *,
    limit: int = MAX_RELATED,
) -> list[str]:
    """O(1) list of graph neighbour IDs for an article version_group.

    Returns [] only when `folder` is a non-default corpus directory (e.g. a
    synthetic test corpus) without a `legal_graph.json` file; never masks a
    missing or corrupted graph on the main committed corpus.
    """
    target_dir = folder or corpus_dir()
    graph_path = target_dir / GRAPH_FILE
    try:
        mtime = graph_path.stat().st_mtime
    except FileNotFoundError:
        if target_dir.resolve() == _DEFAULT_CORPUS_RESOLVED:
            raise
        return []
    index = _related_index(graph_path.resolve(), mtime)
    return list(index.get(article, ())[:limit])


def texts_for_sector(graph: dict[str, Any], sector: str) -> list[dict[str, Any]]:
    """Sources applying to `sector`, sectoral first, with their article counts."""
    target = f"SECTOR:{sector}"
    applying = {e["from"]: e["scope"] for e in graph["edges"]
                if e["type"] == "S_APPLIQUE_AU_SECTEUR" and e["to"] == target}
    status: dict[str, Counter[str]] = {s: Counter() for s in applying}
    for node in graph["nodes"]:
        source = f"SOURCE:{node.get('source_id')}"
        if node["type"] == "ARTICLE" and source in status:
            status[source][node["status"]] += 1
    rows = [{"source": s.removeprefix("SOURCE:"), "scope": scope,
             "articles": dict(status[s])} for s, scope in applying.items()]
    return sorted(rows, key=lambda r: (r["scope"] != "secteur", r["source"]))


def related(graph: dict[str, Any], article: str) -> dict[str, list[dict[str, Any]]]:
    """Neighbours of an article: what it cites, who cites it, its avenants."""
    node = f"ARTICLE:{article}"
    out = [e for e in graph["edges"] if e["from"] == node and e["type"] != "APPARTIENT_A"]
    inc = [e for e in graph["edges"] if e["to"] == node]
    return {
        "cite": [{"to": e["to"], "evidence": e.get("evidence"), "inferred": e.get("inferred")}
                 for e in out if e["type"] == "CITE"],
        "avenants_mentionnes": [{"to": e["to"], "evidence": e.get("evidence")}
                                for e in out if e["type"] == "MENTIONNE_AVENANT"],
        "cite_par": [{"from": e["from"], "evidence": e.get("evidence")}
                     for e in inc if e["type"] == "CITE"],
        "abroge_par": [{"from": e["from"]} for e in inc if e["type"] == "ABROGE"],
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="DS2 legal graph queries")
    parser.add_argument("--sector", help="code D21, ex. banques")
    parser.add_argument("--article", help="version_group, ex. CCS-BTP-ART-39")
    args = parser.parse_args(argv)
    graph = load_graph()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    if args.sector:
        for row in texts_for_sector(graph, args.sector):
            print(f"{row['source']:<28} {row['scope']:<14} {row['articles']}")
    if args.article:
        print(json.dumps(related(graph, args.article), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
