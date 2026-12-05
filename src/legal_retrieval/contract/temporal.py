"""Pure temporal applicability evaluation for legal articles (Sprint 4).

Evaluates whether an article version is in force at a given reference_date
without ever inventing missing dates or legal status. Missing dates (notably
repealed articles with effective_to=None or undated en_vigueur articles) are
surfaced explicitly via temporal_status and temporal_uncertainty.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

# Temporal statuses proven non-applicable at reference_date (excluded by dated search).
EXCLUDED_TEMPORAL_STATUSES = frozenset({"not_yet_in_force", "superseded_or_repealed"})

# Structural document kinds (never assigned an invented legal status).
STRUCTURAL_DOC_KINDS = frozenset({"annexe", "section", "pointeur"})

TEMPORAL_STATUSES = (
    "in_force",
    "not_yet_in_force",
    "superseded_or_repealed",
    "abrogated_date_unknown",
    "superseded_date_unknown",
    "effective_date_unknown",
    "status_unknown",
)


@dataclass(frozen=True)
class TemporalAssessment:
    """Result of evaluating an article's temporal applicability."""

    applicable_at_reference_date: bool
    temporal_status: str
    temporal_uncertainty: bool


def parse_iso_date(value: str | date | None) -> date | None:
    """Parse an ISO YYYY-MM-DD date string or date object; return None when absent."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(value)


def is_structural_doc(article: Mapping[str, Any]) -> bool:
    """True for structural elements (annexe, section, pointeur), False for articles."""
    return article.get("doc_kind", "article") in STRUCTURAL_DOC_KINDS


def evaluate_temporal_applicability(
    article: Mapping[str, Any],
    source: Mapping[str, Any] | None = None,
    reference_date: str | date | None = None,
) -> TemporalAssessment:
    """Evaluate temporal applicability of an article without inventing dates.

    When `reference_date` is provided:
    - effective_from present and reference_date < effective_from
      -> applicable=False, temporal_status="not_yet_in_force".
    - effective_to present and reference_date >= effective_to
      -> applicable=False, temporal_status="superseded_or_repealed".
    - status == "abroge" and effective_to is None
      -> applicable=False, temporal_status="abrogated_date_unknown", uncertainty=True.
    - status == "modifie" and effective_to is None
      -> applicable=False, temporal_status="superseded_date_unknown", uncertainty=True.
    - status == "inconnu"
      -> applicable=False, temporal_status="status_unknown", uncertainty=True.
    - effective_from is None (e.g. status == "en_vigueur" without start date)
      -> applicable=False, temporal_status="effective_date_unknown", uncertainty=True.
    - effective_from <= reference_date and ((effective_to is None and status == "en_vigueur")
      or (effective_to is not None and reference_date < effective_to))
      -> applicable=True, temporal_status="in_force".

    When `reference_date` is None, evaluates current consolidated status
    deterministically without calling date.today() or inventing dates.
    """
    _ = source  # signature parameter; source dates are never invented onto articles
    status = article.get("status", "inconnu")
    eff_from = parse_iso_date(article.get("effective_from"))
    eff_to = parse_iso_date(article.get("effective_to"))
    ref = parse_iso_date(reference_date)
    origin = article.get("effective_from_origin")
    origin_is_override = isinstance(origin, str) and origin.startswith("override:")

    if ref is not None:
        if eff_from is not None and ref < eff_from:
            return TemporalAssessment(False, "not_yet_in_force", origin_is_override)
        if eff_to is not None and ref >= eff_to:
            return TemporalAssessment(False, "superseded_or_repealed", False)
        if status == "abroge" and eff_to is None:
            return TemporalAssessment(False, "abrogated_date_unknown", True)
        if status == "modifie" and eff_to is None:
            return TemporalAssessment(False, "superseded_date_unknown", True)
        if status == "inconnu":
            return TemporalAssessment(False, "status_unknown", True)
        if eff_from is None:
            return TemporalAssessment(False, "effective_date_unknown", True)
        if (eff_to is None and status == "en_vigueur") or (eff_to is not None and ref < eff_to):
            return TemporalAssessment(True, "in_force", origin_is_override)
        return TemporalAssessment(False, "status_unknown", True)

    if status == "abroge":
        if eff_to is None:
            return TemporalAssessment(False, "abrogated_date_unknown", True)
        return TemporalAssessment(False, "superseded_or_repealed", False)
    if status == "modifie":
        if eff_to is None:
            return TemporalAssessment(False, "superseded_date_unknown", True)
        return TemporalAssessment(False, "superseded_or_repealed", False)
    if status == "en_vigueur":
        if eff_from is None:
            return TemporalAssessment(True, "effective_date_unknown", True)
        return TemporalAssessment(True, "in_force", origin_is_override)
    return TemporalAssessment(False, "status_unknown", True)
