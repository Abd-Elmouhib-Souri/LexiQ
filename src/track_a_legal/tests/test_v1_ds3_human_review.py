"""Permanent tests for DS3 human review consistency."""

import json
from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_ds2_ds3_v1_pipeline import (
    pipeline_inputs,
)
from src.track_a_legal.tests.test_v1_ds3_legal_context import (
    context_inputs,
)
from src.track_a_legal.v1_ds3_human_review import (
    validate_reviewed_document_facts,
)
from src.track_a_legal.v1_document_fact_validation import (
    assess_document_fact,
)


def confirm_fact(fact):
    """Apply the transformations authorized by DS1."""

    result = deepcopy(fact)
    result["user_confirmed"] = True
    result["warnings"] = [
        warning
        for warning in result["warnings"]
        if warning != "USER_CONFIRMATION_REQUIRED"
    ]

    return result


@pytest.fixture
def review_inputs(context_inputs):
    """Prepare a partial selection of reviewable facts."""

    request, _, _, _, _ = context_inputs

    originals = deepcopy(request["document_facts"])

    selectable = [
        fact
        for fact in originals
        if assess_document_fact(
            confirm_fact(fact)
        )["eligible_for_established_fact"]
    ]

    assert len(originals) == 3
    assert selectable

    return [
        originals,
        [confirm_fact(selectable[0])],
        [selectable[0]["fact_id"]],
        True,
    ]


def test_partial_human_selection(review_inputs):
    """Preserve the selected fact and unselected identifiers."""

    original = deepcopy(review_inputs)

    result = validate_reviewed_document_facts(
        *review_inputs
    )

    assert result["review_consistency_validated"] is True
    assert result["original_fact_count"] == 3
    assert result["confirmed_fact_count"] == 1
    assert len(result["unselected_fact_ids"]) == 2

    record = result["validated_facts"][0]

    assert record["original_fact"]["user_confirmed"] is False
    assert record["reviewed_fact"]["user_confirmed"] is True

    assert record["reviewed_fact"] == review_inputs[1][0]
    assert record["assessment"][
        "eligible_for_established_fact"
    ] is True

    assert review_inputs == original


def test_all_reviewable_facts(review_inputs):
    """Allow selection of every eligible fact."""

    originals = review_inputs[0]

    reviewed = [
        confirm_fact(fact)
        for fact in originals
        if assess_document_fact(
            confirm_fact(fact)
        )["eligible_for_established_fact"]
    ]

    selection = [
        fact["fact_id"] for fact in reviewed
    ]

    result = validate_reviewed_document_facts(
        originals,
        reviewed,
        selection,
        True,
    )

    assert result["confirmed_fact_count"] == len(selection)


def test_review_does_not_authenticate_reviewer(review_inputs):
    """Never equate structural consistency with authentication."""

    result = validate_reviewed_document_facts(
        *review_inputs
    )

    assert result["confirmation_origin"] == "caller_declared"
    assert result["reviewer_authenticated"] is False
    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None


@pytest.mark.parametrize(
    "scenario,error",
    [
        ("missing_link_confirmation", "Explicit document link"),
        ("numeric_link_confirmation", "Explicit document link"),
        ("empty_selection", "Invalid confirmed fact selection"),
        ("invalid_selection_type", "Invalid confirmed fact selection"),
        ("duplicate_selection", "Duplicate confirmed fact"),
        ("unknown_fact", "Unknown confirmed documentary fact"),
        ("missing_reviewed_fact", "Reviewed documentary coverage"),
        ("extra_reviewed_fact", "Reviewed documentary coverage"),
        ("duplicate_original", "Duplicate original documentary"),
        ("duplicate_reviewed", "Duplicate reviewed documentary"),
        ("preconfirmed_original", "Unexpected original confirmation"),
        ("missing_confirmation", "Unauthorized documentary transformation"),
        ("numeric_confirmation", "Unauthorized documentary transformation"),
        ("modified_value", "Unauthorized documentary transformation"),
        ("modified_subject", "Unauthorized documentary transformation"),
        ("modified_evidence", "Unauthorized documentary transformation"),
        ("modified_document", "Unauthorized documentary transformation"),
        ("modified_citation", "Unauthorized documentary transformation"),
        ("modified_confidence", "Unauthorized documentary transformation"),
        ("injected_warning", "Unauthorized documentary transformation"),
        ("low_confidence", "Documentary fact is not reviewable"),
        ("missing_citation", "Documentary fact is not reviewable"),
        ("injected_authenticity", "Unauthorized documentary transformation"),
        ("non_finite_confidence", "Invalid reviewed documentary structure"),
    ],
)
def test_reject_invalid_review(
    review_inputs, scenario, error
):
    o, r, s, link = deepcopy(review_inputs)

    if scenario == "missing_link_confirmation":
        link = False

    elif scenario == "numeric_link_confirmation":
        link = 1

    elif scenario == "empty_selection":
        s = []

    elif scenario == "invalid_selection_type":
        s = s[0]

    elif scenario == "duplicate_selection":
        s.append(s[0])

    elif scenario == "unknown_fact":
        s = ["UNKNOWN"]

    elif scenario == "missing_reviewed_fact":
        r = []

    elif scenario == "extra_reviewed_fact":
        other = next(
            fact for fact in o
            if fact["fact_id"] != s[0]
        )
        r.append(confirm_fact(other))

    elif scenario == "duplicate_original":
        o.append(deepcopy(o[0]))

    elif scenario == "duplicate_reviewed":
        r.append(deepcopy(r[0]))

    elif scenario == "preconfirmed_original":
        next(
            fact for fact in o
            if fact["fact_id"] == s[0]
        )["user_confirmed"] = True

    elif scenario == "missing_confirmation":
        r[0]["user_confirmed"] = False

    elif scenario == "numeric_confirmation":
        r[0]["user_confirmed"] = 1

    elif scenario == "modified_value":
        r[0]["value"] = "999999.000"

    elif scenario == "modified_subject":
        r[0]["subject_id"] = "OTHER"

    elif scenario == "modified_evidence":
        r[0]["evidence_id"] = "OTHER"

    elif scenario == "modified_document":
        r[0]["document_id"] = "OTHER"

    elif scenario == "modified_citation":
        r[0]["citation"]["page"] = 999

    elif scenario == "modified_confidence":
        r[0]["confidence"] = 0.123

    elif scenario == "injected_warning":
        r[0]["warnings"].append("UNAUTHORIZED")

    elif scenario in ("low_confidence", "missing_citation"):

        original = next(
            fact for fact in o
            if fact["fact_id"] == s[0]
        )

        if scenario == "low_confidence":
            original["confidence"] = 0.89
        else:
            original["citation"] = None

        r[0] = confirm_fact(original)

    elif scenario == "injected_authenticity":
        r[0]["official_authenticity_confirmed"] = True

    elif scenario == "non_finite_confidence":
        r[0]["confidence"] = float("nan")

    # Serialize snapshots to support non-finite rejection tests.
    snapshot = json.dumps(
        [o, r, s, link],
        sort_keys=True,
    )

    with pytest.raises(ValueError, match=error):
        validate_reviewed_document_facts(
            o, r, s, link
        )

    assert json.dumps(
        [o, r, s, link],
        sort_keys=True,
    ) == snapshot


def test_review_output_isolation(review_inputs):
    """Protect original inputs against output mutation."""

    snapshot = deepcopy(review_inputs)

    result = validate_reviewed_document_facts(
        *review_inputs
    )

    result["validated_facts"][0]["original_fact"].clear()
    result["validated_facts"][0]["reviewed_fact"].clear()
    result["unselected_fact_ids"].clear()

    assert review_inputs == snapshot
