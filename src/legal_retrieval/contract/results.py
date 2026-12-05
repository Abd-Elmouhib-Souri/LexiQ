"""One corpus article -> one result item of legal_retrieval_search_response.v0.

Shared by `search` (BM25, D26) and `get_article` (D22): DS1 and DS4 parse ONE
result format, whatever operation produced it.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from ..corpus.store import DATA_FILE, CorpusStore, version_group, version_of
from ..graph.query import related_ids
from .temporal import (
    TemporalAssessment,
    evaluate_temporal_applicability,
    is_structural_doc,
)

__all__ = ["TemporalAssessment", "evaluate_temporal_applicability", "to_result"]


def _iso_or_none(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def to_result(
    article: dict[str, Any],
    store: CorpusStore,
    score: float = 1.0,
    reference_date: str | date | None = None,
) -> dict[str, Any]:
    """LegalArticle (corpus line) -> result item. `score` in [0, 1] (1.0 = exact reference)."""
    source = store.sources.get(article["source_id"], {})
    pdf = f"data/raw/pdf/{Path(source.get('file_name', article['source_id'])).stem}.pdf"
    citation = {"source_file": pdf, "page": article.get("page_start"),
                "article": article["article_label"], "data_file": DATA_FILE,
                "decision_ref": "D20"}  # the corpus itself comes from the D20 loader
    temporal = evaluate_temporal_applicability(article, source, reference_date)
    language = article.get("language")
    if language is None:
        language = source.get("language")
    group = version_group(article["article_id"])
    return {
        "article_id": article["article_id"],
        "source_id": article["source_id"],
        "source_title": source.get("title_ar", article["source_id"]),
        "source_type": source.get("source_type"),
        "official_reference": source.get("official_reference"),
        "publication_date": _iso_or_none(source.get("publication_date")),
        "language": language,
        "article_number": article.get("article_number"),
        "hierarchy_path": article["hierarchy_path"],
        "text": article["text"],  # exact text, never the normalized one (D13)
        "page": article.get("page_start"),  # not in the Tradrly digest yet -> null
        "effective_from": _iso_or_none(article.get("effective_from")),
        "effective_to": _iso_or_none(article.get("effective_to")),
        "status": article["status"],
        "sector": article.get("sector"),
        # D74 : DS4 distingue annexe/section d'un article et lit la provenance de la
        # date ; defauts = ceux de LegalArticle, pour un corpus anterieur a D74
        "doc_kind": article.get("doc_kind", "article"),
        "is_structural": is_structural_doc(article),
        "citable": bool(article.get("citable", True)),
        "effective_from_origin": article.get("effective_from_origin"),
        "related": related_ids(group, store.folder),
        "score": score,
        "version_group": group,
        "version": version_of(article["article_id"]),
        "applicable_at_reference_date": temporal.applicable_at_reference_date,
        "temporal_status": temporal.temporal_status,
        "temporal_uncertainty": temporal.temporal_uncertainty,
        "modified": bool(article.get("modified")),
        "amended_by": article.get("amended_by"),
        "previous_version_available": (False if article["status"] == "abroge"
                                       else article.get("previous_version_available", True)),
        "citation": citation,
    }
