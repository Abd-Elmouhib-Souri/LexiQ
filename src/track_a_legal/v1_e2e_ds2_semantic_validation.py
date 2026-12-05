"""Semantic and temporal validation of DS2 retrieval exchanges."""

from collections import defaultdict
from datetime import date
from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds3_legal_context import (
    _require_identifier,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


def _parse_date(value: Any, label: str) -> date | None:
    """Validate a nullable ISO calendar date without inference."""

    if value is None:
        return None

    if not isinstance(value, str):
        raise ValueError(f"Invalid {label}.")

    try:
        parsed = date.fromisoformat(value)

    except ValueError as exc:
        raise ValueError(f"Invalid {label}.") from exc

    if parsed.isoformat() != value:
        raise ValueError(f"Invalid {label} format.")

    return parsed


def validate_ds2_semantics(
    *,
    ds4_request: dict[str, Any],
    ds2_request: dict[str, Any],
    ds2_response: dict[str, Any],
) -> dict[str, Any]:
    """Validate cross-field DS2 constraints after schema validation.

    This function preserves all returned versions. It does not
    certify corpus completeness or official legal applicability.
    """

    if not all(
        isinstance(value, dict)
        for value in (
            ds4_request,
            ds2_request,
            ds2_response,
        )
    ):
        raise ValueError("Invalid DS2 semantic inputs.")

    ds4 = deepcopy(ds4_request)
    request = deepcopy(ds2_request)
    response = deepcopy(ds2_response)

    # Require successful LIVE-declared retrieval.
    if response.get("contract_version") != "legal_retrieval.v0":
        raise ValueError("Invalid DS2 contract version.")

    if response.get("mode") != "live":
        raise ValueError("Non-LIVE DS2 response rejected.")

    if response.get("status") != "ok":
        raise ValueError("Unsuccessful DS2 response.")

    request_id = _require_identifier(
        request.get("request_id"),
        "DS2 request_id",
    )

    if response.get("request_id") != request_id:
        raise ValueError("DS2 response request_id mismatch.")

    # Never infer an implicit reference date.
    ds4_date = _parse_date(
        ds4.get("reference_date"),
        "DS4 reference_date",
    )

    ds2_date = _parse_date(
        request.get("reference_date"),
        "DS2 reference_date",
    )

    if ds4_date != ds2_date:
        raise ValueError("DS2/DS4 reference_date mismatch.")

    reference_date = ds4_date

    # Require usable, nonempty retrieval collections.
    articles = response.get("results")
    citations = response.get("citations")

    if not isinstance(articles, list) or not articles:
        raise ValueError("Missing DS2 article results.")

    if not isinstance(citations, list) or not citations:
        raise ValueError("Missing DS2 citations.")

    if len(articles) != len(citations):
        raise ValueError("DS2 citation coverage mismatch.")

    top_k = request.get("top_k", 10)

    if type(top_k) is not int or not 1 <= top_k <= 50:
        raise ValueError("Invalid DS2 top_k.")

    groups = defaultdict(list)

    article_ids = set()
    version_keys = set()

    applicable_count = 0

    # Validate article-level citation and temporal consistency.
    for index, article in enumerate(articles):

        if not isinstance(article, dict):
            raise ValueError("Invalid DS2 article.")

        article_id = _require_identifier(
            article.get("article_id"),
            "DS2 article_id",
        )

        if article_id in article_ids:
            raise ValueError("Duplicate DS2 article_id.")

        article_ids.add(article_id)

        group = _require_identifier(
            article.get("version_group"),
            "DS2 version_group",
        )

        version = article.get("version")

        if type(version) is not int or version < 1:
            raise ValueError("Invalid DS2 article version.")

        version_key = (group, version)

        if version_key in version_keys:
            raise ValueError("Duplicate DS2 group version.")

        version_keys.add(version_key)

        # Require exact citation correspondence and ordering.
        citation = article.get("citation")
        global_citation = citations[index]

        if not isinstance(citation, dict):
            raise ValueError("Invalid DS2 article citation.")

        if not isinstance(global_citation, dict):
            raise ValueError("Invalid DS2 global citation.")

        if canonical_fingerprint(
            citation
        ) != canonical_fingerprint(global_citation):

            raise ValueError(
                "DS2 article/global citation mismatch."
            )

        # Preserve unknown pages without fabricating coordinates.
        page = article.get("page")
        citation_page = citation.get("page")

        if page is not None:
            if type(page) is not int or page < 1:
                raise ValueError("Invalid DS2 article page.")

        if citation_page is not None:
            if type(citation_page) is not int or citation_page < 1:
                raise ValueError("Invalid DS2 citation page.")

        if page != citation_page:
            raise ValueError("DS2 article/citation page mismatch.")

        start = _parse_date(
            article.get("effective_from"),
            "DS2 effective_from",
        )

        end = _parse_date(
            article.get("effective_to"),
            "DS2 effective_to",
        )

        if (
            start is not None
            and end is not None
            and start > end
        ):
            raise ValueError("Inverted DS2 effective interval.")

        applicable = article.get(
            "applicable_at_reference_date"
        )

        if type(applicable) is not bool:
            raise ValueError(
                "Invalid DS2 applicability indicator."
            )

        # Only test temporal contradictions against an explicit date.
        # Historical and non-applicable versions remain preserved.
        if applicable and reference_date is not None:

            if start is not None and reference_date < start:
                raise ValueError(
                    "DS2 applicable version not yet effective."
                )

            if end is not None and reference_date > end:
                raise ValueError(
                    "DS2 applicable version already expired."
                )

        if applicable:
            applicable_count += 1

        groups[group].append({
            "article_id": article_id,
            "version": version,
            "applicable_at_reference_date": applicable,
        })

    # D17: top_k counts version groups, not article versions.
    if len(groups) > top_k:
        raise ValueError("DS2 top_k version group limit exceeded.")

    # At most one version can be declared applicable per group.
    for versions in groups.values():

        applicable_versions = [
            item
            for item in versions
            if item["applicable_at_reference_date"] is True
        ]

        if len(applicable_versions) > 1:
            raise ValueError(
                "Multiple applicable DS2 versions in one group."
            )

    return {
        "semantic_validation_version": (
            "ds4_e2e_ds2_semantic_validation.v1"
        ),
        "ds2_request_id": request_id,
        "semantic_constraints_validated": True,
        "article_count": len(articles),
        "citation_count": len(citations),
        "version_group_count": len(groups),
        "applicable_version_count": applicable_count,
        "top_k": top_k,
        "reference_date": (
            reference_date.isoformat()
            if reference_date is not None
            else None
        ),
        "explicit_reference_date_available": (
            reference_date is not None
        ),
        "returned_versions_preserved": True,
        "corpus_version_completeness_verified": False,
        "independent_temporal_applicability_verified": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "legal_conclusion": None,
    }
