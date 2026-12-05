"""Regression tests for secure DS3 multi-document context."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_v1_ds3_legal_context import (
    context_inputs,
    pipeline_inputs,
)
from src.track_a_legal.tools.ds3_v1_document_facts import (
    convert_ds3_facts_to_v1,
)
from src.track_a_legal.v1_document_fact_validation import (
    assess_document_fact,
)
from src.track_a_legal.v1_ds3_multi_document_context import (
    build_ds3_multi_document_context,
)


def replace_identifier(value, old, new):
    """Replace document identifiers in synthetic test data."""

    if isinstance(value, dict):
        return {
            key: replace_identifier(item, old, new)
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [
            replace_identifier(item, old, new)
            for item in value
        ]

    if isinstance(value, str):
        return value.replace(old, new)

    return value


@pytest.fixture
def multi_context_inputs(context_inputs):
    """Prepare two independent synthetic documentary responses."""

    request, analysis, first, subject, links = deepcopy(
        context_inputs
    )

    first_id = first["document_id"]
    second_id = first_id + "-SECOND"

    second = replace_identifier(
        first, first_id, second_id
    )

    second["request_id"] = first["request_id"] + "-SECOND"

    request["evidence"].append({
        "evidence_id": "EV-DS3-002",
        "type": "document",
        "description": "Second synthetic payslip",
        "source": "Fixture DS3",
    })

    documents = [
        {
            "response": first,
            "subject_id": subject,
            "document_links": links,
        },
        {
            "response": second,
            "subject_id": subject,
            "document_links": {
                second_id: "EV-DS3-002",
            },
        },
    ]

    facts = []

    for document in documents:
        converted = convert_ds3_facts_to_v1(
            document["response"],
            document["subject_id"],
            request["evidence"],
            document["document_links"],
        )

        assert len(converted) == 3
        facts.extend(converted)

    assert len(facts) == 6
    assert len({fact["fact_id"] for fact in facts}) == 6

    request["document_facts"] = facts

    analysis["document_fact_assessments"] = [
        assess_document_fact(fact)
        for fact in facts
    ]

    return [request, analysis, documents]


def test_valid_multi_document_context(multi_context_inputs):
    """Preserve all documents and facts without certification."""

    original = deepcopy(multi_context_inputs)

    context = build_ds3_multi_document_context(
        *multi_context_inputs
    )

    assert context["document_count"] == 2
    assert context["fact_count"] == 6
    assert context["association_status"] == "caller_declared"
    assert context["assessment_status"] == "pending_verification"
    assert context["official_authenticity_confirmed"] is False
    assert context["user_confirmed"] is False
    assert context["lawyer_validated"] is False
    assert context["legal_conclusion"] is None

    for item, document in zip(
        context["documents"],
        multi_context_inputs[2],
    ):
        assert item["original_ds3_response"] == document["response"]
        assert len(item["documentary_facts"]) == 3

    assert multi_context_inputs == original


# Reject conflicts and incomplete documentary coverage.
@pytest.mark.parametrize(
    "scenario,error",
    [
        (
            "duplicate_document",
            "Duplicate DS3 document identifier",
        ),
        (
            "missing_document",
            "Incomplete multi-document fact coverage",
        ),
        (
            "foreign_case",
            "DS3 case_id mismatch",
        ),
        (
            "unknown_subject",
            "Unknown documentary subject",
        ),
        (
            "duplicate_fact",
            "Duplicate request documentary fact",
        ),
        (
            "missing_assessment",
            "Global documentary coverage mismatch",
        ),
        (
            "missing_link",
            "No usable DS3 documentary facts",
        ),
        (
            "modified_fact",
            "Inconsistent DS4 documentary fact",
        ),
        (
            "unexpected_field",
            "Invalid DS3 document entry fields",
        ),
        (
            "duplicate_evidence",
            "Duplicate evidence identifier",
        ),
        (
            "empty_documents",
            "Incomplete multi-document fact coverage",
        ),
    ],
)
def test_rejects_unsafe_multi_document_context(
    multi_context_inputs, scenario, error
):
    request, analysis, documents = multi_context_inputs

    if scenario == "duplicate_document":
        documents.append(deepcopy(documents[0]))

    elif scenario == "missing_document":
        documents.pop()

    elif scenario == "foreign_case":
        documents[1]["response"]["case_id"] = "OTHER-CASE"

    elif scenario == "unknown_subject":
        documents[1]["subject_id"] = "UNKNOWN"

    elif scenario == "duplicate_fact":
        request["document_facts"].append(
            deepcopy(request["document_facts"][0])
        )

    elif scenario == "missing_assessment":
        analysis["document_fact_assessments"].pop()

    elif scenario == "missing_link":
        documents[1]["document_links"].clear()

    elif scenario == "modified_fact":
        request["document_facts"][3]["value"] = "999999.000"

    elif scenario == "unexpected_field":
        documents[0]["official_authenticity_confirmed"] = True

    elif scenario == "duplicate_evidence":
        request["evidence"].append(
            deepcopy(request["evidence"][0])
        )

    elif scenario == "empty_documents":
        documents.clear()

    original = deepcopy(multi_context_inputs)

    with pytest.raises(ValueError, match=error):
        build_ds3_multi_document_context(
            *multi_context_inputs
        )

    assert multi_context_inputs == original


def test_empty_document_context(multi_context_inputs):
    """Allow a case without documentary facts."""

    request, analysis, _ = multi_context_inputs

    request["document_facts"] = []
    analysis["document_fact_assessments"] = []

    context = build_ds3_multi_document_context(
        request, analysis, []
    )

    assert context["document_count"] == 0
    assert context["fact_count"] == 0
    assert context["documents"] == []
    assert context["assessment_status"] == "not_provided"


def test_multi_document_deep_copy_isolation(
    multi_context_inputs
):
    """Protect original data against output mutation."""

    original = deepcopy(multi_context_inputs)

    context = build_ds3_multi_document_context(
        *multi_context_inputs
    )

    context["documents"][0]["original_ds3_response"].clear()
    context["documents"][1]["documentary_facts"].clear()

    assert multi_context_inputs == original


def test_independent_multi_document_contexts(
    multi_context_inputs
):
    """Prevent mutation across independently generated contexts."""

    first = build_ds3_multi_document_context(
        *multi_context_inputs
    )

    second = build_ds3_multi_document_context(
        *multi_context_inputs
    )

    original = deepcopy(second)

    first["documents"][0]["original_ds3_response"].clear()
    first["documents"].clear()

    assert second == original
