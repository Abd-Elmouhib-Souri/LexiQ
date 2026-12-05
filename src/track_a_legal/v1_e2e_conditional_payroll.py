"""Conditional payroll correlation for strict DS4 E2E."""

from copy import deepcopy

from src.track_a_legal.v1_conditional_payroll_context import (
    validate_conditional_payroll_context,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


from src.track_a_legal.tools.document_evidence_orchestration import (
    collect_document_evidence_links,
)
from src.track_a_legal.tools.ds3_v2_contract_validation import (
    validate_ds3_live_response,
)


import unicodedata

from src.track_a_legal.v1_conditional_payroll_business import (
    _usable,
    assess_conditional_payroll_business,
)


def _normalized_identity(value):
    """Normalize names without fuzzy matching or inference."""

    if not isinstance(value, str):
        return ""

    return " ".join(
        unicodedata.normalize("NFKC", value).casefold().split()
    )


def _require(condition, message):
    """Reject incomplete or inconsistent associations."""
    if not condition:
        raise ValueError(message)


def validate_e2e_conditional_payroll(
    *,
    request,
    ds3_documents,
    ds5_exchanges,
    conditional_context,
    salary_resolution,
):
    """Validate conditional associations without establishing legal facts."""

    request = deepcopy(request)
    documents = deepcopy(ds3_documents)
    exchanges = deepcopy(ds5_exchanges)
    resolution = deepcopy(salary_resolution)

    # Validate the original conditional envelope.
    context = validate_conditional_payroll_context(
        case_id=request["case_id"],
        exchanges=exchanges,
        context=conditional_context,
    )

    # Require a resolved backend salary correlation.
    _require(
        isinstance(resolution, dict)
        and resolution.get("resolution_version")
        == "ds4_salary_correlation_resolution.v1"
        and resolution.get("correlation_origin")
        == "configured_backend_provider"
        and resolution.get("backend_trust_checks_passed") is True
        and resolution.get("independent_reference_matched") is True
        and resolution.get("correlation_consistency_validated") is True,
        "Trusted salary resolution required.",
    )

    _require(
        resolution.get("case_id") == request["case_id"]
        and resolution.get("request_id") == request["request_id"],
        "Conditional salary resolution scope mismatch.",
    )

    correlation = resolution.get("correlation")

    _require(
        isinstance(correlation, dict)
        and canonical_fingerprint(correlation)
        == resolution.get("correlation_sha256"),
        "Conditional salary correlation integrity mismatch.",
    )

    # Verify that the declared subject belongs to the case.
    subjects = [
        party for party in request.get("parties", [])
        if party.get("party_id") == context["subject_id"]
    ]

    _require(
        len(subjects) == 1,
        "Conditional payroll subject mismatch.",
    )

    # Verify that the declared evidence belongs to the case.
    evidence = [
        item for item in request.get("evidence", [])
        if item.get("evidence_id") == context["evidence_id"]
    ]

    _require(
        len(evidence) == 1,
        "Conditional payroll evidence mismatch.",
    )

    # Locate the exact original DS3 document.
    matching_documents = [
        document for document in documents
        if document.get("response", {}).get("document_id")
        == context["document_id"]
    ]

    _require(
        len(matching_documents) == 1,
        "Conditional payroll document mismatch.",
    )

    document = matching_documents[0]
    response = document["response"]

    _require(
        response.get("case_id") == request["case_id"]
        and response.get("request_id") == context["source_request_id"]
        and document.get("subject_id") == context["subject_id"],
        "Conditional DS3 identity mismatch.",
    )

    # Validate the original DS3 response and its identifiers.
    validate_ds3_live_response(
        response,
        expected_case_id=request["case_id"],
    )

    # Require an explicit document-to-evidence association.
    document_links = document.get("document_links")

    _require(
        isinstance(document_links, dict)
        and document_links.get(context["document_id"])
        == context["evidence_id"],
        "Conditional document evidence link mismatch.",
    )

    # Reuse the existing documentary association validator.
    links = collect_document_evidence_links(
        request.get("evidence", []),
        [response],
        document_links,
    )

    _require(
        len(links) == 1
        and links[0]["document_id"] == context["document_id"]
        and links[0]["evidence_id"] == context["evidence_id"],
        "Conditional documentary association rejected.",
    )

    # Compare the declared storage reference with case evidence.
    _require(
        evidence[0].get("source") == context["source_reference"],
        "Conditional documentary source reference mismatch.",
    )

    # Index original citations without accepting duplicate identifiers.
    citations = response.get("citations")

    _require(
        isinstance(citations, list),
        "Missing original DS3 citations.",
    )

    original_citations = {
        item["citation_id"]: item
        for item in citations
    }

    _require(
        len(original_citations) == len(citations),
        "Duplicate original DS3 citation identifier.",
    )

    # Verify every minimized citation against its original.
    for item in context["documentary_provenance"]:
        original = original_citations.get(item["citation_id"])

        _require(
            original is not None,
            "Unknown conditional documentary citation.",
        )

        _require(
            original.get("document_id") == item["document_id"]
            and type(original.get("page")) is int
            and original["page"] == item["page"],
            "Conditional documentary citation mismatch.",
        )

    # Require a readable employee identity from the DS3 document.
    employee_field = (
        response["result"]["fields"].get("employee_name") or {}
    )

    _require(
        _usable(
            employee_field,
            original_citations,
            context["document_id"],
        ),
        "Conditional documentary identity unavailable.",
    )

    # Retrieve the explicitly associated DS4 party.
    associated_parties = [
        party
        for party in request.get("parties", [])
        if party.get("party_id") == context["subject_id"]
    ]

    _require(
        len(associated_parties) == 1,
        "Conditional subject association ambiguous.",
    )

    document_name = _normalized_identity(
        employee_field.get("value")
    )

    party_name = _normalized_identity(
        associated_parties[0].get("name")
    )

    _require(
        bool(document_name)
        and document_name == party_name,
        "Conditional documentary identity mismatch.",
    )

    # Index the original DS5 exchanges.
    exchange_index = {
        exchange["request"]["request_id"]: exchange
        for exchange in exchanges
    }

    associations = correlation.get("associations")

    _require(
        isinstance(associations, list),
        "Invalid resolved salary associations.",
    )

    association_index = {
        item["ds5_request_id"]: item
        for item in associations
    }

    _require(
        len(association_index) == len(associations)
        and set(association_index) == set(exchange_index),
        "Conditional association coverage mismatch.",
    )

    # Bind each conditional scenario to the resolved salary association.
    document_sha256 = canonical_fingerprint(document)

    for scenario in context["scenarios"]:
        request_id = scenario["request_id"]
        association = association_index[request_id]
        exchange = exchange_index[request_id]

        _require(
            association["association_mode"] == "document_linked",
            "Conditional payroll requires document-linked association.",
        )

        _require(
            association["subject_id"] == context["subject_id"]
            and context["document_id"] in association["document_ids"],
            "Conditional scenario association mismatch.",
        )

        _require(
            association["ds5_exchange_sha256"]
            == canonical_fingerprint({
                "request": exchange["request"],
                "response": exchange["response"],
            }),
            "Conditional DS5 exchange integrity mismatch.",
        )

        bindings = [
            item for item in association["document_bindings"]
            if item["document_id"] == context["document_id"]
        ]

        _require(
            len(bindings) == 1
            and bindings[0]["document_sha256"] == document_sha256,
            "Conditional DS3 document integrity mismatch.",
        )

    # Keep technical correlation separate from authenticated provenance.
    # Assess documentary business consistency without legal inference.
    business_assessment = assess_conditional_payroll_business(
        ds3_response=response,
        ds5_exchanges=ds5_exchanges,
        conditional_context=context,
    )

    return {
        "validation_version": (
            "ds4_e2e_conditional_payroll_validation.v1"
        ),
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "conditional_context_sha256": canonical_fingerprint(context),
        "salary_correlation_sha256": resolution["correlation_sha256"],
        "scenario_count": len(context["scenarios"]),
        "correlation_consistency_validated": True,
        "conditional_context_authenticated": False,
        "document_evidence_consistency_validated": True,
        "documentary_identity_consistency_validated": True,
        "employee_identity_authenticated": False,
        "documentary_citation_consistency_validated": True,
        "business_assessment_performed": True,
        "business_assessment": business_assessment,
        "no_detected_documentary_conflict": (
            business_assessment[
                "no_detected_documentary_conflict"
            ]
        ),
        "human_confirmation_verified": False,
        "documentary_provenance_verified": False,
        "official_authenticity_confirmed": False,
        "lawyer_validated": False,
        "salary_debt": None,
        "legal_conclusion": None,
        "conditional_payroll_context": deepcopy(context),
    }
