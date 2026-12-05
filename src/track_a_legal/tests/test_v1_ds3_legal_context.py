"""Regression tests for secure DS3 documentary context."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_ds2_ds3_v1_pipeline import (
    pipeline_inputs,
)
from src.track_a_legal.tools.ds3_v1_document_facts import (
    convert_ds3_facts_to_v1,
)
from src.track_a_legal.v1_document_fact_validation import (
    assess_document_fact,
)
from src.track_a_legal.v1_ds3_legal_context import (
    build_ds3_legal_context,
)


@pytest.fixture
def context_inputs(pipeline_inputs):
    """Prepare independent documentary inputs."""

    request = deepcopy(pipeline_inputs["ds4_request"])
    response = deepcopy(pipeline_inputs["ds3_response"])
    subject_id = pipeline_inputs["subject_id"]
    links = deepcopy(pipeline_inputs["document_links"])

    # Complete only the local synthetic fixture.
    request["parties"] = [{
        "party_id": subject_id,
        "name": "Test documentary subject",
        "role": "employee",
    }]

    response["case_id"] = request["case_id"]

    facts = convert_ds3_facts_to_v1(
        response,
        subject_id,
        request["evidence"],
        links,
    )

    assert len(facts) == 3

    request["document_facts"] = facts

    analysis = {
        "case_id": request["case_id"],
        "document_fact_assessments": [
            assess_document_fact(fact)
            for fact in facts
        ],
    }

    return [request, analysis, response, subject_id, links]


def test_valid_documentary_context(context_inputs):
    """Preserve documentary data without certifying authenticity."""

    original = deepcopy(context_inputs)

    context = build_ds3_legal_context(*context_inputs)

    assert len(context["documentary_facts"]) == 3
    assert context["case_id"] == context_inputs[0]["case_id"]
    assert context["original_ds3_response"] == context_inputs[2]
    assert context["subject_id"] == context_inputs[3]
    assert context["original_document_links"] == context_inputs[4]

    assert context["association_status"] == "caller_declared"
    assert context["assessment_status"] == "pending_verification"
    assert context["official_authenticity_confirmed"] is False
    assert context["user_confirmed"] is False
    assert context["lawyer_validated"] is False
    assert context["legal_conclusion"] is None

    for item in context["documentary_facts"]:
        assert item["provenance"]["currency"] == "TND"
        assert item["fact"]["evidence_id"] == "EV-DS3-001"
        assert item["fact"]["user_confirmed"] is False
        assert (
            item["assessment"]["eligible_for_established_fact"]
            is False
        )

    assert context_inputs == original


# Reject unsafe or inconsistent documentary inputs.
@pytest.mark.parametrize(
    "scenario,error",
    [
        ("analysis_case", "DS4 analysis case_id mismatch"),
        ("ds3_case", "DS3 case_id mismatch"),
        ("unknown_subject", "Unknown documentary subject"),
        ("missing_parties", "Unknown documentary subject"),
        ("duplicate_party", "Duplicate party identifier"),
        ("duplicate_evidence", "Duplicate evidence identifier"),
        ("missing_link", "No usable DS3 documentary facts"),
        ("modified_value", "Inconsistent DS4 documentary fact"),
        ("modified_citation", "Inconsistent DS4 documentary fact"),
        ("user_confirmation", "Inconsistent DS4 documentary fact"),
        ("duplicate_fact", "Duplicate request documentary fact"),
        ("missing_assessment", "assessment coverage mismatch"),
        ("forged_assessment", "Inconsistent documentary assessment"),
        ("mock_response", "LIVE response required"),
        ("unknown_evidence", "Inconsistent DS4 documentary fact"),
    ],
)
def test_rejects_unsafe_documentary_context(
    context_inputs, scenario, error
):
    request, analysis, response, subject_id, links = context_inputs

    fact = request["document_facts"][0]

    if scenario == "analysis_case":
        analysis["case_id"] = "OTHER-CASE"

    elif scenario == "ds3_case":
        response["case_id"] = "OTHER-CASE"

    elif scenario == "unknown_subject":
        context_inputs[3] = "UNKNOWN-SUBJECT"

    elif scenario == "missing_parties":
        request["parties"].clear()

    elif scenario == "duplicate_party":
        request["parties"].append(
            deepcopy(request["parties"][0])
        )

    elif scenario == "duplicate_evidence":
        request["evidence"].append(
            deepcopy(request["evidence"][0])
        )

    elif scenario == "missing_link":
        links.clear()

    elif scenario == "modified_value":
        fact["value"] = "999999.000"

    elif scenario == "modified_citation":
        fact["citation"]["exact_excerpt"] = "Modified excerpt"

    elif scenario == "user_confirmation":
        fact["user_confirmed"] = True

    elif scenario == "duplicate_fact":
        request["document_facts"].append(deepcopy(fact))

    elif scenario == "missing_assessment":
        analysis["document_fact_assessments"].pop()

    elif scenario == "forged_assessment":
        analysis["document_fact_assessments"][0].update(
            eligible_for_established_fact=True,
            reasons=[],
        )

    elif scenario == "mock_response":
        response.update(
            mode="mock",
            computed_by="document_intelligence.mock",
        )

    elif scenario == "unknown_evidence":
        fact["evidence_id"] = "UNKNOWN-EVIDENCE"

    original = deepcopy(context_inputs)

    with pytest.raises(ValueError, match=error):
        build_ds3_legal_context(*context_inputs)

    assert context_inputs == original


def test_documentary_context_deep_copy_isolation(context_inputs):
    """Prevent returned context from mutating original inputs."""

    original = deepcopy(context_inputs)

    context = build_ds3_legal_context(*context_inputs)

    context["original_ds3_response"]["case_id"] = "MODIFIED"
    context["original_document_links"].clear()
    context["documentary_facts"][0]["fact"]["value"] = "0.000"

    assert context_inputs == original


def test_documentary_context_independent_results(context_inputs):
    """Prevent mutation between separately generated contexts."""

    first = build_ds3_legal_context(*context_inputs)
    second = build_ds3_legal_context(*context_inputs)

    original = deepcopy(second)

    first["original_ds3_response"]["case_id"] = "MODIFIED"
    first["documentary_facts"].clear()

    assert second == original
