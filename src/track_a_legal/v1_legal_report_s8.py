"""S8: structured and traceable preliminary legal report."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import json

from src.track_a_legal.v1_ds3_document_projection import (
    build_ds3_document_projection,
)

from src.track_a_legal.v1_ds3_mixed_document_projection import (
    build_ds3_mixed_document_projection,
)
from src.track_a_legal.v1_ds3_review_trust import (
    ReviewTrustVerifier,
)

from src.track_a_legal.v1_document_fact_validation import (
    classify_document_confidence,
)

from src.track_a_legal.v1_document_review_details import (
    build_document_review_details,
)

from src.track_a_legal.v1_ds5_legal_context import (
    build_ds5_legal_context,
)


def _get_s7_content(
    deliverable_s7: dict[str, Any],
    section_id: str,
) -> list[dict[str, Any]]:
    """Retrieve a section from S7 without modifying its content."""

    matches = [
        section
        for section in deliverable_s7["sections"]
        if section.get("section_id") == section_id
    ]

    if len(matches) != 1:
        raise ValueError(f"Missing or duplicate S7 section: {section_id}")

    content = matches[0].get("content")

    if not isinstance(content, list):
        raise ValueError(f"Invalid S7 section content: {section_id}")

    return deepcopy(content)



def _reject_unauthorized_legal_conclusions(value: Any) -> None:
    """Reject non-null legal conclusions at any nesting level."""

    if isinstance(value, dict):
        for key, item in value.items():
            if key == "legal_conclusion" and item is not None:
                raise ValueError(
                    "Unauthorized legal conclusion in S7 input."
                )

            _reject_unauthorized_legal_conclusions(item)

    elif isinstance(value, list):
        for item in value:
            _reject_unauthorized_legal_conclusions(item)


def _validate_ds5_salary_context(
    context: Any,
    case_id: str,
) -> dict[str, Any]:
    """Rebuild and validate the salary context before S8 propagation."""

    if not isinstance(context, dict):
        raise ValueError("Invalid DS5 salary context.")

    if context.get("case_id") != case_id:
        raise ValueError("DS5 context case_id mismatch.")

    assessments = context.get("salary_assessments")

    if not isinstance(assessments, list):
        raise ValueError("Invalid DS5 salary assessments.")

    exchanges = []

    for assessment in assessments:
        if not isinstance(assessment, dict):
            raise ValueError("Invalid DS5 assessment.")

        if not all(
            key in assessment
            for key in ("original_request", "original_response")
        ):
            raise ValueError("Missing original DS5 exchange.")

        exchanges.append({
            "case_id": case_id,
            "request": deepcopy(assessment["original_request"]),
            "response": deepcopy(assessment["original_response"]),
        })

    # Recompute the entire context from the original exchanges.
    rebuilt = build_ds5_legal_context(case_id, exchanges)

    # Reject modified amounts, statuses or legal safety indicators.
    if rebuilt != context:
        raise ValueError("Inconsistent DS5 salary context.")

    return rebuilt


from src.track_a_legal.v1_conditional_payroll_context import (
    validate_conditional_payroll_context,
)

def generate_legal_report_s8(
    request: dict[str, Any],
    analysis: dict[str, Any],
    deliverable_s7: dict[str, Any],
    *,
    include_document_review_details: bool = False,
    conditional_payroll_context: dict[str, Any] | None = None,
    conditional_ds5_exchanges: list[dict[str, Any]] | None = None,
    expected_ds3_context_sha256: str | None = None,
    ds3_documents: list[dict[str, Any]] | None = None,
    ds3_mixed_documents: list[dict[str, Any]] | None = None,
    ds3_review_verifier: ReviewTrustVerifier | None = None,
) -> dict[str, Any]:
    """Generate ten traceable sections without legal conclusions."""


    # An integrity reference is meaningful only in mixed mode.
    if (
        expected_ds3_context_sha256 is not None
        and ds3_mixed_documents is None
    ):
        raise ValueError(
            "Documentary integrity reference requires mixed documents."
        )


    # Validate the three required input structures.
    if not all(
        isinstance(value, dict)
        for value in (request, analysis, deliverable_s7)
    ):
        raise ValueError("Invalid S8 input structures.")

    case_id = request.get("case_id")

    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError("Missing or invalid case_id.")

    # Prevent mixing information from different cases.
    if analysis.get("case_id") != case_id:
        raise ValueError("Analysis case_id mismatch.")

    if deliverable_s7.get("case_id") != case_id:
        raise ValueError("S7 case_id mismatch.")

    # Require the expected preparatory S7 deliverable.
    if deliverable_s7.get("lawyer_validated") is not False:
        raise ValueError("Unexpected S7 lawyer validation status.")

    # Reject unauthorized nested legal conclusions before copying S7.
    _reject_unauthorized_legal_conclusions(deliverable_s7)

    # Extract existing S7 sections without changing their content.
    facts = _get_s7_content(deliverable_s7, "S7-01")
    declarations = _get_s7_content(deliverable_s7, "S7-02")
    rules = _get_s7_content(deliverable_s7, "S7-03")
    interpretation = _get_s7_content(deliverable_s7, "S7-04")
    strategy = _get_s7_content(deliverable_s7, "S7-05")

    # Preserve original case information.
    parties = deepcopy(request.get("parties", []))
    evidence = deepcopy(request.get("evidence", []))
    timeline = deepcopy(analysis.get("timeline", []))

    # Preserve explicit event-evidence links only.
    evidence_ids = {
        item["evidence_id"]
        for item in evidence
        if isinstance(item, dict) and isinstance(item.get("evidence_id"), str)
    }

    evidence_traceability = []

    for event in request.get("events", []):
        if not isinstance(event, dict):
            continue

        for evidence_id in event.get("evidence_ids", []):
            if evidence_id in evidence_ids:
                evidence_traceability.append({
                    "event_id": event["event_id"],
                    "evidence_id": evidence_id,
                    "relation": "explicit_request_link",
                })

    # Preserve timeline references separately from explicit evidence links.
    timeline_source_links = []
    seen_timeline_links = set()

    for event in timeline:
        event_id = event.get("event_id")

        for source_id in event.get("source_ids", []):

            # Retain only references matching known evidence identifiers.
            if source_id not in evidence_ids:
                continue

            link = (event_id, source_id)

            # Prevent duplicate timeline references.
            if link in seen_timeline_links:
                continue

            seen_timeline_links.add(link)

            timeline_source_links.append({
                "event_id": event_id,
                "evidence_id": source_id,
                "relation": "timeline_source_reference",
                "independently_verified": False,
            })

    # Explain why timeline references are not confirmed evidence links.
    event_evidence_link_explanation = {
        "explicit_links_origin": "request.events.evidence_ids",
        "timeline_links_origin": "analysis.timeline.source_ids",
        "number_of_explicit_links": len(evidence_traceability),
        "number_of_timeline_links": len(timeline_source_links),
        "timeline_references_promoted_to_explicit_links": False,
        "independent_verification_performed": False,
        "status": (
            "timeline_references_without_explicit_links"
            if timeline_source_links and not evidence_traceability
            else "separate_reference_categories"
        ),
    }

    # Preserve documentary uncertainties using identifiers and reason codes.
    confidence_by_fact = {
        fact["fact_id"]: classify_document_confidence(
            fact.get("confidence")
        )
        for fact in request.get("document_facts", [])
    }

    documentary_uncertainties = [
        {
            "fact_id": item["fact_id"],
            "eligible_for_established_fact": False,
            "reasons": deepcopy(item["reasons"]),
            "confidence_status": confidence_by_fact.get(
                item["fact_id"],
                "NOT_AVAILABLE",
            ),
        }
        for item in analysis.get("document_fact_assessments", [])
        if item["eligible_for_established_fact"] is False
    ]

    # Preserve missing claim references without inventing evidence.
    claim_reference_gaps = []

    for claim in analysis.get("claim_traceability", []):
        coverage = claim.get("reference_coverage", {})
        missing = coverage.get("missing_link_types", [])

        if missing:
            claim_reference_gaps.append({
                "claim_id": claim["claim_id"],
                "missing_link_types": deepcopy(missing),
                "status": "unverified",
            })

    # Collect diagnostics without inventing missing information.
    diagnostics = {
        "reference_errors": deepcopy(
            analysis.get("reference_errors", [])
        ),
        "legal_version_errors": deepcopy(
            analysis.get("legal_version_errors", [])
        ),
        "temporal_consistency_findings": deepcopy(
            analysis.get("temporal_consistency_findings", [])
        ),
        "missing_information": deepcopy(
            request.get("missing_information", [])
        ),
        "contradictions": deepcopy(
            request.get("contradictions", [])
        ),
    }

    # Expose existing uncertainties without disclosing raw document values.
    diagnostics["documentary_uncertainties"] = documentary_uncertainties
    diagnostics["claim_reference_gaps"] = claim_reference_gaps

    # Preserve explicitly excluded sources as diagnostics only.
    exclusion_codes = {
        "NON_CITABLE_LEGAL_SOURCE",
        "POINTER_NOT_LEGAL_SUPPORT",
        "CITABILITY_METADATA_CONTRADICTION",
    }

    excluded_sources = {}

    for collection in (
        "legal_source_assessments",
        "legal_temporal_assessments",
    ):
        for assessment in analysis.get(collection, []):
            reasons = [
                reason
                for reason in assessment.get("reasons", [])
                if reason in exclusion_codes
            ]

            if reasons:
                source_id = assessment["source_id"]
                entry = excluded_sources.setdefault(
                    source_id,
                    {
                        "source_id": source_id,
                        "reasons": [],
                        "eligible_for_legal_conclusion": False,
                    },
                )

                for reason in reasons:
                    if reason not in entry["reasons"]:
                        entry["reasons"].append(reason)

    # Preserve the historical report shape when no exclusion exists.
    if excluded_sources:
        diagnostics["excluded_legal_sources"] = list(
            excluded_sources.values()
        )

    # Build the ten report sections.
    sections = [
        {
            "section_id": "S8-01",
            "title": "Identification du dossier",
            "content": {
                "case_id": case_id,
                "request_id": request.get("request_id"),
                "contract_version": request.get("contract_version"),
                "lang": request.get("lang"),
            },
        },
        {
            "section_id": "S8-02",
            "title": "Resume general",
            "content": {
                "analysis_status": analysis.get("analysis_status"),
                "number_of_parties": len(parties),
                "number_of_events": len(request.get("events", [])),
                "number_of_claims": len(request.get("claims", [])),
                "number_of_evidence": len(evidence),
                "number_of_document_facts": len(
                    request.get("document_facts", [])
                ),
            },
        },
        {
            "section_id": "S8-03",
            "title": "Parties concernees",
            "content": parties,
        },
        {
            "section_id": "S8-04",
            "title": "Faits et elements documentaires",
            "content": facts,
        },
        {
            "section_id": "S8-05",
            "title": "Declarations et demandes",
            "content": declarations,
        },
        {
            "section_id": "S8-06",
            "title": "Chronologie des evenements",
            "content": timeline,
        },
        {
            "section_id": "S8-07",
            "title": "Preuves et tracabilite",
            "content": {
                "evidence": evidence,
                "explicit_event_evidence_links": evidence_traceability,
                "timeline_source_links": timeline_source_links,
                "event_evidence_link_explanation": event_evidence_link_explanation,
            },
        },
        {
            "section_id": "S8-08",
            "title": "Sources et regles juridiques",
            "content": rules,
        },
        {
            "section_id": "S8-09",
            "title": "Incertitudes et contradictions",
            "content": diagnostics,
        },
        {
            "section_id": "S8-10",
            "title": "Interpretation et strategie juridique",
            "content": {
                "interpretation": interpretation,
                "strategy": strategy,
                "legal_conclusion": None,
            },
        },
    ]

    # Return an independent preliminary report.
    # Reject S7 rules inconsistent with the current DS4 analysis.
    from src.track_a_legal.v1_five_pillars import build_five_pillars

    expected_rules = build_five_pillars(
        analysis
    )["pillars"]["regles"]

    supplied_rules = next(
        section["content"]
        for section in deliverable_s7["sections"]
        if section["section_id"] == "S7-03"
    )

    if supplied_rules != expected_rules:
        raise ValueError(
            "S7 legal rules inconsistent with DS4 analysis"
        )

    report = {
        "report_version": "track_a_legal_report_s8.v1",
        "case_id": case_id,
        "document_status": "preparatory",
        "lawyer_validated": False,
        "legal_conclusion": None,
        "sections": sections,
    }

    # Revalidate DS5 context instead of trusting a direct copy.
    if "ds5_salary_context" in deliverable_s7:
        report["ds5_salary_context"] = _validate_ds5_salary_context(
            deliverable_s7["ds5_salary_context"],
            case_id,
        )

    # Never trust conditional payroll annotations from S7 alone.
    has_conditional_context = (
        "conditional_payroll_context" in deliverable_s7
    )

    if (
        has_conditional_context
        != (conditional_payroll_context is not None)
        or has_conditional_context
        != (conditional_ds5_exchanges is not None)
    ):
        raise ValueError("Incomplete S8 conditional payroll inputs.")

    if has_conditional_context:
        if "ds5_salary_context" not in report:
            raise ValueError("Missing S8 DS5 salary context.")

        # Rebuild the official salary context independently.
        expected_salary_context = build_ds5_legal_context(
            case_id,
            conditional_ds5_exchanges,
        )

        if expected_salary_context != report["ds5_salary_context"]:
            raise ValueError("Conditional DS5 exchange mismatch.")

        # Validate annotations against the independent original inputs.
        expected_conditional_context = (
            validate_conditional_payroll_context(
                case_id=case_id,
                exchanges=conditional_ds5_exchanges,
                context=conditional_payroll_context,
            )
        )

        if (
            expected_conditional_context
            != deliverable_s7["conditional_payroll_context"]
        ):
            raise ValueError("Inconsistent S7 conditional payroll context.")

        report["conditional_payroll_context"] = deepcopy(
            expected_conditional_context
        )

    # Never trust a documentary projection supplied by S7.
    has_ds3_context = "ds3_document_context" in deliverable_s7

    # Reject simultaneous legacy and mixed documentary modes.
    if (
        ds3_documents is not None
        and ds3_mixed_documents is not None
    ):
        raise ValueError("Conflicting S8 DS3 documentary modes.")

    has_documentary_inputs = (
        ds3_documents is not None
        or ds3_mixed_documents is not None
    )

    if has_ds3_context != has_documentary_inputs:
        raise ValueError("Incomplete S8 DS3 documentary inputs.")

    if (
        ds3_review_verifier is not None
        and ds3_mixed_documents is None
    ):
        raise ValueError("Unexpected S8 DS3 review verifier.")

    if has_ds3_context:
        supplied_projection = deliverable_s7[
            "ds3_document_context"
        ]

        if not isinstance(supplied_projection, dict):
            raise ValueError("Invalid S7 DS3 documentary context.")

        # Reconstruct the projection from original documentary inputs.
        if ds3_mixed_documents is not None:

            if supplied_projection.get("projection_version") != (
                "ds4_ds3_mixed_document_projection.v1"
            ):
                raise ValueError(
                    "Unexpected S7 mixed documentary projection version."
                )

            expected_projection = (
                build_ds3_mixed_document_projection(
                    expected_context_sha256=expected_ds3_context_sha256,
                    request=request,
                    analysis=analysis,
                    documents=ds3_mixed_documents,
                    verifier=ds3_review_verifier,
                )
            )

        else:

            expected_projection = build_ds3_document_projection(
                request=request,
                analysis=analysis,
                documents=ds3_documents,
            )

        # Compare canonical JSON to distinguish booleans from numbers.
        try:
            supplied_json = json.dumps(
                supplied_projection,
                sort_keys=True,
                allow_nan=False,
            )

            expected_json = json.dumps(
                expected_projection,
                sort_keys=True,
                allow_nan=False,
            )

        except (TypeError, ValueError) as exc:
            raise ValueError(
                "Invalid S7 DS3 documentary projection."
            ) from exc

        if supplied_json != expected_json:
            raise ValueError("Inconsistent S7 DS3 documentary projection.")

        # Propagate only the independently reconstructed projection.
        report["ds3_document_context"] = expected_projection

    # Detailed review is disabled by default.
    if not isinstance(include_document_review_details, bool):
        raise ValueError("Invalid documentary review option.")

    has_review_details = "document_review_details" in deliverable_s7

    if has_review_details != include_document_review_details:
        raise ValueError("Incomplete documentary review inputs.")

    if include_document_review_details:

        if has_documentary_inputs:
            raise ValueError(
                "Detailed review cannot be combined with minimized DS3 modes."
            )

        expected_details = build_document_review_details(
            request,
            analysis,
        )

        # Compare strict JSON to reject altered review details.
        supplied_json = json.dumps(
            deliverable_s7["document_review_details"],
            sort_keys=True,
            allow_nan=False,
        )

        expected_json = json.dumps(
            expected_details,
            sort_keys=True,
            allow_nan=False,
        )

        if supplied_json != expected_json:
            raise ValueError("Inconsistent documentary review details.")

        report["document_review_details"] = expected_details

    return report
