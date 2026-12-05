"""Permanent qualification of DS3/DS5 salary correlation."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_v1_e2e_orchestrator import (
    e2e_inputs,
    mixed_inputs,
    multi_reviewed_inputs,
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
)

from src.track_a_legal.v1_e2e_salary_correlation import (
    validate_salary_correlation,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


@pytest.fixture
def correlation_inputs(e2e_inputs):
    """Build explicit associations from qualified test sources."""

    inputs, _, _ = deepcopy(e2e_inputs)

    request = inputs["request"]
    documents = inputs["ds3_documents"]
    exchanges = inputs["ds5_exchanges"]

    document = documents[0]

    document_id = document["response"]["document_id"]
    subject_id = document["subject_id"]

    associations = []

    for index, exchange in enumerate(exchanges):

        linked = index == 0

        associations.append({
            "ds5_request_id": exchange["request"]["request_id"],
            "association_mode": (
                "document_linked"
                if linked
                else "independent_simulation"
            ),
            "subject_id": subject_id if linked else None,
            "document_ids": [document_id] if linked else [],
        })

    inputs["correlation_manifest"] = {
        "correlation_version": "ds4_salary_correlation.v1",
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "associations": associations,
    }

    return inputs


def test_complete_salary_correlation(correlation_inputs):
    """Validate all nine exchanges without inventing associations."""

    args = correlation_inputs
    snapshot = deepcopy(args)

    result = validate_salary_correlation(**args)

    assert result["validation_version"] == (
        "ds4_salary_correlation_validation.v1"
    )

    assert result["correlation_consistency_validated"] is True
    assert result["salary_exchange_count"] == 9
    assert result["document_linked_count"] == 1
    assert result["independent_simulation_count"] == 8

    assert len(result["associations"]) == 9

    assert result["case_id"] == args["request"]["case_id"]
    assert result["request_id"] == args["request"]["request_id"]

    assert args == snapshot


def test_document_linked_association(correlation_inputs):
    """Preserve explicit employee and document identities."""

    result = validate_salary_correlation(
        **correlation_inputs
    )

    linked = next(
        association
        for association in result["associations"]
        if association["association_mode"] == "document_linked"
    )

    document = correlation_inputs["ds3_documents"][0]

    assert linked["subject_id"] == document["subject_id"]

    assert linked["document_ids"] == [
        document["response"]["document_id"]
    ]

    assert linked["association_authenticated"] is False


def test_independent_simulations(correlation_inputs):
    """Never attribute independent simulations to an employee."""

    result = validate_salary_correlation(
        **correlation_inputs
    )

    simulations = [
        item
        for item in result["associations"]
        if item["association_mode"] == "independent_simulation"
    ]

    assert len(simulations) == 8

    for item in simulations:

        assert item["subject_id"] is None
        assert item["document_ids"] == []
        assert item["document_bindings"] == []


def test_original_exchange_fingerprints(correlation_inputs):
    """Bind every association to its exact original DS5 exchange."""

    result = validate_salary_correlation(
        **correlation_inputs
    )

    exchange_index = {
        exchange["request"]["request_id"]: exchange
        for exchange in correlation_inputs["ds5_exchanges"]
    }

    for association in result["associations"]:

        exchange = exchange_index[
            association["ds5_request_id"]
        ]

        expected = canonical_fingerprint({
            "request": exchange["request"],
            "response": exchange["response"],
        })

        assert association["ds5_exchange_sha256"] == expected


def test_document_fingerprint(correlation_inputs):
    """Bind a document association to the exact original source."""

    result = validate_salary_correlation(
        **correlation_inputs
    )

    document = correlation_inputs["ds3_documents"][0]

    linked = next(
        item
        for item in result["associations"]
        if item["association_mode"] == "document_linked"
    )

    assert linked["document_bindings"] == [{
        "document_id": document["response"]["document_id"],
        "document_sha256": canonical_fingerprint(document),
    }]


def test_empty_salary_collection(correlation_inputs):
    """Support an explicitly empty salary collection."""

    args = deepcopy(correlation_inputs)

    args["ds5_exchanges"] = []
    args["correlation_manifest"]["associations"] = []

    result = validate_salary_correlation(**args)

    assert result["salary_exchange_count"] == 0
    assert result["document_linked_count"] == 0
    assert result["independent_simulation_count"] == 0
    assert result["associations"] == []


def test_all_independent_simulations(correlation_inputs):
    """Permit independent salary calculations without documents."""

    args = deepcopy(correlation_inputs)

    args["ds3_documents"] = []

    for association in args["correlation_manifest"]["associations"]:

        association["association_mode"] = "independent_simulation"
        association["subject_id"] = None
        association["document_ids"] = []

    result = validate_salary_correlation(**args)

    assert result["independent_simulation_count"] == 9
    assert result["document_linked_count"] == 0


def test_multiple_documents_same_subject(correlation_inputs):
    """Allow explicit associations to multiple documents of one subject."""

    args = deepcopy(correlation_inputs)

    documents = args["ds3_documents"]
    subject_id = documents[0]["subject_id"]

    # Synthetic association-only fixture.
    documents[1]["subject_id"] = subject_id

    linked = args["correlation_manifest"]["associations"][0]

    linked["document_ids"] = [
        document["response"]["document_id"]
        for document in documents
    ]

    result = validate_salary_correlation(**args)

    item = next(
        association
        for association in result["associations"]
        if association["association_mode"] == "document_linked"
    )

    assert len(item["document_bindings"]) == 2


def test_deterministic_association_order(correlation_inputs):
    """Produce identical results independently of collection order."""

    args = deepcopy(correlation_inputs)

    original = validate_salary_correlation(**args)

    args["ds3_documents"].reverse()
    args["ds5_exchanges"].reverse()
    args["correlation_manifest"]["associations"].reverse()

    reordered = validate_salary_correlation(**args)

    assert original == reordered


def test_legal_safety(correlation_inputs):
    """Never transform structural correlation into legal proof."""

    result = validate_salary_correlation(
        **correlation_inputs
    )

    for field in (
        "association_authenticated",
        "salary_amount_comparison_performed",
        "temporal_business_consistency_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
    ):
        assert result[field] is False

    assert result["association_origin"] == "caller_declared"
    assert result["salary_debt"] is None
    assert result["legal_conclusion"] is None

    for association in result["associations"]:

        assert association["association_authenticated"] is False
        assert association["salary_debt"] is None
        assert association["legal_conclusion"] is None


@pytest.mark.parametrize(
    "scenario",
    [
        "invalid_request",
        "invalid_documents",
        "invalid_exchanges",
        "invalid_manifest",
        "missing_case_id",
        "missing_request_id",
        "wrong_version",
        "foreign_case",
        "foreign_request",
        "unexpected_manifest_field",
        "missing_associations",
        "invalid_associations",
        "omitted_association",
        "duplicate_association",
        "unexpected_salary_id",
        "blank_salary_id",
        "invalid_association_mode",
        "unexpected_association_field",
        "simulation_with_subject",
        "simulation_with_document",
        "linked_without_subject",
        "linked_without_documents",
        "unknown_subject",
        "unknown_document",
        "duplicate_document_ids",
        "invalid_document_ids",
        "blank_document_id",
        "foreign_document_case",
        "unknown_document_subject",
        "duplicate_document",
        "duplicate_salary_exchange",
        "invalid_salary_contract",
        "salary_request_mismatch",
        "cross_subject_association",
    ],
)
def test_reject_invalid_correlations(
    correlation_inputs, scenario
):
    """Reject malformed, incomplete or inconsistent associations."""

    args = deepcopy(correlation_inputs)

    request = args["request"]
    documents = args["ds3_documents"]
    exchanges = args["ds5_exchanges"]

    manifest = args["correlation_manifest"]
    associations = manifest["associations"]

    linked = associations[0]
    simulation = associations[1]

    if scenario == "invalid_request":
        args["request"] = []

    elif scenario == "invalid_documents":
        args["ds3_documents"] = None

    elif scenario == "invalid_exchanges":
        args["ds5_exchanges"] = None

    elif scenario == "invalid_manifest":
        args["correlation_manifest"] = []

    elif scenario == "missing_case_id":
        request.pop("case_id")

    elif scenario == "missing_request_id":
        request.pop("request_id")

    elif scenario == "wrong_version":
        manifest["correlation_version"] = "INVALID"

    elif scenario == "foreign_case":
        manifest["case_id"] = "OTHER"

    elif scenario == "foreign_request":
        manifest["request_id"] = "OTHER"

    elif scenario == "unexpected_manifest_field":
        manifest["unexpected"] = True

    elif scenario == "missing_associations":
        manifest.pop("associations")

    elif scenario == "invalid_associations":
        manifest["associations"] = {}

    elif scenario == "omitted_association":
        associations.pop()

    elif scenario == "duplicate_association":
        associations.append(deepcopy(linked))

    elif scenario == "unexpected_salary_id":
        linked["ds5_request_id"] = "OTHER"

    elif scenario == "blank_salary_id":
        linked["ds5_request_id"] = " "

    elif scenario == "invalid_association_mode":
        linked["association_mode"] = "AUTOMATIC"

    elif scenario == "unexpected_association_field":
        linked["association_authenticated"] = True

    elif scenario == "simulation_with_subject":
        simulation["subject_id"] = linked["subject_id"]

    elif scenario == "simulation_with_document":
        simulation["document_ids"] = deepcopy(
            linked["document_ids"]
        )

    elif scenario == "linked_without_subject":
        linked["subject_id"] = None

    elif scenario == "linked_without_documents":
        linked["document_ids"] = []

    elif scenario == "unknown_subject":
        linked["subject_id"] = "UNKNOWN"

    elif scenario == "unknown_document":
        linked["document_ids"] = ["UNKNOWN"]

    elif scenario == "duplicate_document_ids":
        linked["document_ids"] *= 2

    elif scenario == "invalid_document_ids":
        linked["document_ids"] = "INVALID"

    elif scenario == "blank_document_id":
        linked["document_ids"] = [" "]

    elif scenario == "foreign_document_case":
        documents[0]["response"]["case_id"] = "OTHER"

    elif scenario == "unknown_document_subject":
        documents[0]["subject_id"] = "UNKNOWN"

    elif scenario == "duplicate_document":
        documents.append(deepcopy(documents[0]))

    elif scenario == "duplicate_salary_exchange":
        exchanges.append(deepcopy(exchanges[0]))

    elif scenario == "invalid_salary_contract":
        exchanges[0]["response"]["contract_version"] = (
            "INVALID"
        )

    elif scenario == "salary_request_mismatch":
        exchanges[0]["response"]["request_id"] = "OTHER"

    elif scenario == "cross_subject_association":

        # Create a distinct party for the association-only test.
        party = deepcopy(request["parties"][0])

        party["party_id"] = "OTHER-SUBJECT-645"

        request["parties"].append(party)

        linked["subject_id"] = party["party_id"]

        # Ensure this is a genuine cross-subject association.
        assert linked["subject_id"] != documents[0]["subject_id"]

    snapshot = deepcopy(args)

    with pytest.raises(ValueError):

        validate_salary_correlation(**args)

    assert args == snapshot


def test_cross_subject_rejection_reason(correlation_inputs):
    """Verify the exact cross-subject protection mechanism."""

    args = deepcopy(correlation_inputs)

    party = deepcopy(args["request"]["parties"][0])

    party["party_id"] = "OTHER-SUBJECT-645"

    args["request"]["parties"].append(party)

    args["correlation_manifest"]["associations"][0][
        "subject_id"
    ] = party["party_id"]

    with pytest.raises(
        ValueError,
        match="Cross-subject salary association rejected",
    ):

        validate_salary_correlation(**args)


def test_input_output_isolation(correlation_inputs):
    """Keep sources and correlation results independent."""

    snapshot = deepcopy(correlation_inputs)

    result = validate_salary_correlation(
        **correlation_inputs
    )

    result["associations"].clear()

    assert correlation_inputs == snapshot
