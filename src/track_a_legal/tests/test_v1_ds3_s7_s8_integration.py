"""Permanent integration tests for DS3, DS5, S7 and S8."""

import json
from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_v1_ds3_multi_document_context import (
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
)
from src.track_a_legal.tests.test_v1_ds5_s7_s8_integration import (
    REQUESTS,
    RESPONSE_MAP,
    assert_legal_safety,
)
from src.track_a_legal.v1_case_analysis import (
    analyze_case_v1,
    VALIDATOR,
)
from src.track_a_legal.v1_handler import (
    handle_v1,
    _RESPONSE_VALIDATOR,
)
from src.track_a_legal.v1_ds3_document_projection import (
    build_ds3_document_projection,
)
from src.track_a_legal.v1_ds5_legal_context import (
    build_ds5_legal_context,
)
from src.track_a_legal.v1_legal_deliverables_s7 import (
    generate_legal_deliverables_s7,
)
from src.track_a_legal.v1_legal_report_s8 import (
    generate_legal_report_s8,
)


@pytest.fixture
def joint_inputs(multi_context_inputs):
    """Prepare a synthetic case with both DS3 and DS5."""

    request, _, documents = deepcopy(multi_context_inputs)
    analysis = analyze_case_v1(request)

    exchanges = [
        {
            "case_id": request["case_id"],
            "request": deepcopy(item),
            "response": deepcopy(
                RESPONSE_MAP[item["request_id"]]
            ),
        }
        for item in REQUESTS
    ]

    return request, analysis, documents, exchanges


def build_deliverables(inputs):
    """Generate independently validated S7 and S8 deliverables."""

    request, analysis, documents, exchanges = inputs

    s7 = generate_legal_deliverables_s7(
        analysis,
        ds5_exchanges=exchanges,
        ds3_request=request,
        ds3_documents=documents,
    )

    s8 = generate_legal_report_s8(
        request,
        analysis,
        s7,
        ds3_documents=documents,
    )

    return s7, s8


def collect_keys(value):
    """Collect nested keys to detect raw documentary fields."""

    keys = set()

    if isinstance(value, dict):
        keys.update(value)

        for item in value.values():
            keys.update(collect_keys(item))

    elif isinstance(value, list):
        for item in value:
            keys.update(collect_keys(item))

    return keys


def test_complete_ds4_contract(joint_inputs):
    """Keep the official DS4 request and response compatible."""

    request, analysis, _, _ = joint_inputs

    VALIDATOR.validate(request)

    response = handle_v1(request)
    _RESPONSE_VALIDATOR.validate(response)

    assert response["status"] == "ok"
    assert analysis["reference_errors"] == []
    assert len(analysis["document_fact_assessments"]) == 6
    assert analysis["analysis_status"] == "insufficient_evidence"
    assert response["result"]["legal_conclusion"] is None
    assert "ds3_document_context" not in response


def test_documentary_projection_minimization(joint_inputs):
    """Preserve references without exposing raw documentary data."""

    request, analysis, documents, _ = joint_inputs

    projection = build_ds3_document_projection(
        request, analysis, documents
    )

    forbidden = {
        "original_ds3_response",
        "original_document_links",
        "raw_response",
        "raw_text",
        "exact_excerpt",
        "excerpt",
        "value",
        "field",
        "bbox",
        "provenance",
        "confidence",
        "period",
    }

    assert not forbidden.intersection(
        collect_keys(projection)
    )

    assert projection["document_count"] == 2
    assert projection["fact_count"] == 6

    count = 0
    fact_ids = set()

    for document in projection["documents"]:
        for fact in document["documentary_facts"]:

            fact_ids.add(fact["fact_id"])

            assert set(fact["citations"]) == {
                "monetary_source",
                "period_start_source",
                "period_end_source",
            }

            for citation in fact["citations"].values():

                assert set(citation) == {
                    "citation_id",
                    "document_id",
                    "page",
                }

                assert citation["citation_id"]
                assert citation["document_id"] == (
                    document["document_id"]
                )
                assert type(citation["page"]) is int
                assert citation["page"] >= 1

                count += 1

    assert count == 18

    assert fact_ids == {
        fact["fact_id"]
        for fact in request["document_facts"]
    }


def test_joint_context_propagation(joint_inputs):
    """Keep DS3 and DS5 independent within the same case."""

    original = deepcopy(joint_inputs)

    request, analysis, documents, exchanges = joint_inputs

    s7, s8 = build_deliverables(joint_inputs)

    expected_ds3 = build_ds3_document_projection(
        request, analysis, documents
    )

    expected_ds5 = build_ds5_legal_context(
        request["case_id"], exchanges
    )

    for deliverable in (s7, s8):

        ds3 = deliverable["ds3_document_context"]
        ds5 = deliverable["ds5_salary_context"]

        assert ds3 == expected_ds3
        assert ds5 == expected_ds5

        assert ds3["document_count"] == 2
        assert ds3["fact_count"] == 6
        assert len(ds5["salary_assessments"]) == 9

        assert ds3["case_id"] == ds5["case_id"]
        assert ds3["case_id"] == request["case_id"]

        assert ds3["official_authenticity_confirmed"] is False
        assert ds3["user_confirmed"] is False

        assert ds5["salary_debt"] is None

        assert_legal_safety(deliverable)

        assert "original_ds3_response" not in (
            collect_keys(deliverable)
        )

    assert joint_inputs == original


def test_legacy_sections_preserved(joint_inputs):
    """Preserve historical sections and optional behavior."""

    request, analysis, _, _ = joint_inputs

    legacy_s7 = generate_legal_deliverables_s7(analysis)

    legacy_s8 = generate_legal_report_s8(
        request, analysis, legacy_s7
    )

    s7, s8 = build_deliverables(joint_inputs)

    assert len(s7["sections"]) == 5
    assert len(s8["sections"]) == 10

    for enriched, legacy in (
        (s7, legacy_s7),
        (s8, legacy_s8),
    ):
        comparison = deepcopy(enriched)
        comparison.pop("ds3_document_context")
        comparison.pop("ds5_salary_context")

        assert comparison == legacy


# Reject invalid inputs during S7 construction.
@pytest.mark.parametrize(
    "scenario,error",
    [
        ("missing_request", "Incomplete DS3"),
        ("missing_documents", "Incomplete DS3"),
        ("foreign_ds3_case", "DS3 case_id mismatch"),
        ("foreign_ds5_case", "DS5 case_id mismatch"),
        ("duplicate_document", "Duplicate DS3 document"),
        ("duplicate_exchange", "Duplicate DS5 request"),
        ("modified_fact", "Inconsistent DS4 documentary fact"),
        ("forged_assessment", "Inconsistent documentary assessment"),
        ("missing_document", "Incomplete multi-document"),
        ("unknown_subject", "Unknown documentary subject"),
    ],
)
def test_s7_rejects_invalid_inputs(
    joint_inputs, scenario, error
):
    r, a, d, e = deepcopy(joint_inputs)

    if scenario == "missing_request":
        r = None

    elif scenario == "missing_documents":
        d = None

    elif scenario == "foreign_ds3_case":
        d[0]["response"]["case_id"] = "OTHER"

    elif scenario == "foreign_ds5_case":
        e[0]["case_id"] = "OTHER"

    elif scenario == "duplicate_document":
        d.append(deepcopy(d[0]))

    elif scenario == "duplicate_exchange":
        e.append(deepcopy(e[0]))

    elif scenario == "modified_fact":
        r["document_facts"][0]["value"] = "999999.000"

    elif scenario == "forged_assessment":
        a["document_fact_assessments"][0].update(
            eligible_for_established_fact=True,
            reasons=[],
        )

    elif scenario == "missing_document":
        d.pop()

    elif scenario == "unknown_subject":
        d[0]["subject_id"] = "UNKNOWN"

    original = deepcopy((r, a, d, e))

    with pytest.raises(ValueError, match=error):
        generate_legal_deliverables_s7(
            a,
            ds5_exchanges=e,
            ds3_request=r,
            ds3_documents=d,
        )

    assert (r, a, d, e) == original


# Reject manipulated projections during S8 reconstruction.
@pytest.mark.parametrize(
    "scenario",
    [
        "missing_sources",
        "missing_projection",
        "null_projection",
        "foreign_case",
        "document_count",
        "fact_count",
        "citation",
        "authenticity",
        "user_confirmation",
        "lawyer_validation",
        "legal_conclusion",
        "numeric_boolean",
        "raw_response",
        "missing_document",
        "modified_source_fact",
        "unknown_subject",
        "non_finite_number",
        "ds5_association",
        "salary_debt",
    ],
)
def test_s8_rejects_manipulated_context(
    joint_inputs, scenario
):
    r, a, d, e = deepcopy(joint_inputs)

    s7 = generate_legal_deliverables_s7(
        a,
        ds5_exchanges=e,
        ds3_request=r,
        ds3_documents=d,
    )

    p = s7["ds3_document_context"]

    if scenario == "missing_sources":
        d = None

    elif scenario == "missing_projection":
        s7.pop("ds3_document_context")

    elif scenario == "null_projection":
        s7["ds3_document_context"] = None

    elif scenario == "foreign_case":
        p["case_id"] = "OTHER"

    elif scenario == "document_count":
        p["document_count"] = 999

    elif scenario == "fact_count":
        p["fact_count"] = 999

    elif scenario == "citation":
        p["documents"][0]["documentary_facts"][0][
            "citations"
        ]["monetary_source"]["page"] = 999

    elif scenario == "authenticity":
        p["official_authenticity_confirmed"] = True

    elif scenario == "user_confirmation":
        p["user_confirmed"] = True

    elif scenario == "lawyer_validation":
        p["lawyer_validated"] = True

    elif scenario == "legal_conclusion":
        p["legal_conclusion"] = "Unauthorized"

    elif scenario == "numeric_boolean":
        p["user_confirmed"] = 0

    elif scenario == "raw_response":
        p["original_ds3_response"] = deepcopy(
            d[0]["response"]
        )

    elif scenario == "missing_document":
        d.pop()

    elif scenario == "modified_source_fact":
        r["document_facts"][0]["value"] = "999999.000"

    elif scenario == "unknown_subject":
        d[0]["subject_id"] = "UNKNOWN"

    elif scenario == "non_finite_number":
        p["fact_count"] = float("nan")

    elif scenario == "ds5_association":
        s7["ds5_salary_context"][
            "association_status"
        ] = "authenticated"

    elif scenario == "salary_debt":
        s7["ds5_salary_context"][
            "salary_debt"
        ] = "9999.000"

    # Serialize the snapshot to support the NaN rejection case.
    original = json.dumps(
        [r, a, d, s7],
        sort_keys=True,
    )

    with pytest.raises(ValueError):
        generate_legal_report_s8(
            r,
            a,
            s7,
            ds3_documents=d,
        )

    assert json.dumps(
        [r, a, d, s7],
        sort_keys=True,
    ) == original


def test_empty_documentary_projection(joint_inputs):
    """Allow an explicitly empty documentary context."""

    request, _, _, exchanges = deepcopy(joint_inputs)

    request["document_facts"] = []
    analysis = analyze_case_v1(request)

    s7, s8 = build_deliverables(
        (request, analysis, [], exchanges)
    )

    for deliverable in (s7, s8):
        context = deliverable["ds3_document_context"]

        assert context["document_count"] == 0
        assert context["fact_count"] == 0
        assert context["assessment_status"] == "not_provided"


def test_joint_context_isolation(joint_inputs):
    """Prevent cross-context and cross-deliverable mutation."""

    original = deepcopy(joint_inputs)

    s7, s8 = build_deliverables(joint_inputs)

    original_s7 = deepcopy(s7)
    original_ds5 = deepcopy(s8["ds5_salary_context"])

    s8["ds3_document_context"]["documents"].clear()

    assert s8["ds5_salary_context"] == original_ds5

    s8["ds5_salary_context"]["salary_assessments"].clear()

    assert s7 == original_s7
    assert joint_inputs == original
