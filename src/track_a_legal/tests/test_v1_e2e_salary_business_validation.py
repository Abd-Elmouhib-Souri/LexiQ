"""Permanent qualification of DS3/DS5 business assessments."""

from copy import deepcopy
from datetime import date

import pytest

import src.track_a_legal.v1_e2e_salary_business_validation as business

from src.track_a_legal.tests.test_v1_e2e_salary_correlation import (
    correlation_inputs,
    e2e_inputs,
    mixed_inputs,
    multi_reviewed_inputs,
    multi_context_inputs,
    context_inputs,
    pipeline_inputs,
)

from src.track_a_legal.v1_e2e_salary_business_validation import (
    assess_salary_business_consistency,
    PROFESSIONAL_FIELDS,
    _parse_date,
    _assess_document_period,
)


def linked_assessment(result):
    """Return the explicitly associated salary assessment."""

    return next(
        item
        for item in result["assessments"]
        if item["association_mode"] == "document_linked"
    )


def test_complete_business_assessment(correlation_inputs):
    """Assess every original DS5 exchange."""

    snapshot = deepcopy(correlation_inputs)

    result = assess_salary_business_consistency(
        **correlation_inputs
    )

    assert result["assessment_version"] == (
        "ds4_salary_business_assessment.v1"
    )

    assert result["structural_correlation_validated"] is True
    assert result["business_assessment_performed"] is True
    assert result["salary_exchange_count"] == 9

    assert len(result["assessments"]) == 9

    assert result["case_id"] == (
        correlation_inputs["request"]["case_id"]
    )

    assert correlation_inputs == snapshot


def test_declared_party_role(correlation_inputs):
    """Preserve the role without authenticating employment."""

    result = assess_salary_business_consistency(
        **correlation_inputs
    )

    linked = linked_assessment(result)

    party = next(
        item
        for item in correlation_inputs["request"]["parties"]
        if item["party_id"] == linked["subject_id"]
    )

    assert linked["declared_party_role"] == party["role"]
    assert linked["employee_role_verified"] is False


def test_professional_field_preservation(correlation_inputs):
    """Preserve declared professional hypotheses and origins."""

    result = assess_salary_business_consistency(
        **correlation_inputs
    )

    exchanges = {
        item["request"]["request_id"]: item
        for item in correlation_inputs["ds5_exchanges"]
    }

    for assessment in result["assessments"]:

        exchange = exchanges[assessment["ds5_request_id"]]

        params = exchange["request"]["params"]

        fields = assessment["professional_fields"]

        assert set(fields) == set(PROFESSIONAL_FIELDS)

        for field in PROFESSIONAL_FIELDS:

            assert fields[field]["value"] == params.get(field)

            assert fields[field]["declared_origin"] == (
                (params.get("origines") or {}).get(field)
            )

            assert fields[field]["independently_verified"] is False


def test_missing_professional_information(correlation_inputs):
    """Never infer missing professional values."""

    result = assess_salary_business_consistency(
        **correlation_inputs
    )

    missing = next(
        item
        for item in result["assessments"]
        if item["ds5_request_id"].startswith("demo-rapport-07")
    )

    assert missing["calculation_date"] is None

    assert missing["calculation_date_status"] == "missing"

    assert missing["professional_fields"]["categorie"][
        "availability"
    ] == "missing"

    assert missing["professional_fields"]["categorie"][
        "value"
    ] is None


def test_independent_simulations(correlation_inputs):
    """Never assign independent simulations to documentary periods."""

    result = assess_salary_business_consistency(
        **correlation_inputs
    )

    simulations = [
        item
        for item in result["assessments"]
        if item["association_mode"] == "independent_simulation"
    ]

    assert len(simulations) == 8

    for item in simulations:

        assert item["temporal_status"] == "not_applicable"

        assert item["subject_id"] is None

        assert item["declared_party_role"] is None

        assert item["document_period_assessments"] == []


def test_real_documentary_period(correlation_inputs):
    """Read the actual period from qualified DS3 provenance."""

    result = assess_salary_business_consistency(
        **correlation_inputs
    )

    linked = linked_assessment(result)

    document = correlation_inputs["ds3_documents"][0]

    fields = document["response"]["result"]["fields"]

    start = fields["period_start"]["value"]
    end = fields["period_end"]["value"]

    print("ORIGINAL DS3 PERIOD START:", repr(start))
    print("ORIGINAL DS3 PERIOD END:", repr(end))

    assessment = linked["document_period_assessments"][0]

    assert assessment["period_start"] == start

    assert assessment["period_end"] == end

    calculation = date.fromisoformat(
        linked["calculation_date"]
    )

    expected = (
        "within_document_period"
        if date.fromisoformat(start)
        <= calculation
        <= date.fromisoformat(end)
        else "outside_document_period"
    )

    assert assessment["temporal_status"] == expected


@pytest.mark.parametrize(
    "value,expected_status",
    [
        ("2026-03-01", "available"),
        ("2024-02-29", "available"),
        (None, "missing"),
        ("", "invalid"),
        ("2026-02-29", "invalid"),
        ("2026-13-01", "invalid"),
        ("2026-01-32", "invalid"),
        ("20260301", "invalid"),
        ("01/03/2026", "invalid"),
        ("2026-03-01T00:00:00", "invalid"),
        (20260301, "invalid"),
        (True, "invalid"),
    ],
)
def test_strict_iso_date_parsing(value, expected_status):
    """Accept only explicit valid calendar dates."""

    parsed, status = _parse_date(value)

    assert status == expected_status

    if expected_status == "available":

        assert parsed.isoformat() == value

    else:

        assert parsed is None


@pytest.mark.parametrize(
    "calculation,expected_status",
    [
        ("2026-03-01", "within_document_period"),
        ("2026-03-15", "within_document_period"),
        ("2026-03-31", "within_document_period"),
        ("2026-02-28", "outside_document_period"),
        ("2026-04-01", "outside_document_period"),
        (None, "not_verifiable"),
    ],
)
def test_document_period_boundaries(
    monkeypatch, calculation, expected_status
):
    """Test inclusive period boundaries using isolated provenance."""

    document = {
        "subject_id": "SUBJECT-653",
        "response": {
            "document_id": "DOCUMENT-653",
        },
    }

    provenance = {
        "FACT-653": {
            "period_start_source": {
                "field": {"value": "2026-03-01"},
            },
            "period_end_source": {
                "field": {"value": "2026-03-31"},
            },
        },
    }

    monkeypatch.setattr(
        business,
        "build_document_provenance",
        lambda *args: deepcopy(provenance),
    )

    calculation_date, _ = _parse_date(calculation)

    result = _assess_document_period(
        document,
        calculation_date,
    )

    assert result["temporal_status"] == expected_status


@pytest.mark.parametrize(
    "start,end,expected_reason",
    [
        (
            None,
            "2026-03-31",
            "DOCUMENT_PERIOD_UNAVAILABLE_OR_INVALID",
        ),
        (
            "2026-03-01",
            None,
            "DOCUMENT_PERIOD_UNAVAILABLE_OR_INVALID",
        ),
        (
            "2026-02-30",
            "2026-03-31",
            "DOCUMENT_PERIOD_UNAVAILABLE_OR_INVALID",
        ),
        (
            "2026-04-01",
            "2026-03-31",
            "INVALID_DOCUMENT_PERIOD_ORDER",
        ),
    ],
)
def test_invalid_document_period(
    monkeypatch, start, end, expected_reason
):
    """Never construct a valid period from invalid observations."""

    document = {
        "subject_id": "SUBJECT-653",
        "response": {
            "document_id": "DOCUMENT-653",
        },
    }

    provenance = {
        "FACT-653": {
            "period_start_source": {
                "field": {"value": start},
            },
            "period_end_source": {
                "field": {"value": end},
            },
        },
    }

    monkeypatch.setattr(
        business,
        "build_document_provenance",
        lambda *args: deepcopy(provenance),
    )

    result = _assess_document_period(
        document,
        date(2026, 3, 15),
    )

    assert result["temporal_status"] == "not_verifiable"

    assert result["reason"] == expected_reason


def test_missing_documentary_provenance(monkeypatch):
    """Never invent a missing documentary period."""

    document = {
        "subject_id": "SUBJECT-653",
        "response": {
            "document_id": "DOCUMENT-653",
        },
    }

    monkeypatch.setattr(
        business,
        "build_document_provenance",
        lambda *args: {},
    )

    result = _assess_document_period(
        document,
        date(2026, 3, 15),
    )

    assert result["temporal_status"] == "not_verifiable"
    assert result["reason"] == "DOCUMENT_PERIOD_UNAVAILABLE"


def test_conflicting_document_periods(monkeypatch):
    """Do not select an arbitrary conflicting period."""

    document = {
        "subject_id": "SUBJECT-653",
        "response": {
            "document_id": "DOCUMENT-653",
        },
    }

    provenance = {
        f"FACT-{month}": {
            "period_start_source": {
                "field": {"value": f"2026-{month}-01"},
            },
            "period_end_source": {
                "field": {"value": f"2026-{month}-30"},
            },
        }
        for month in ("03", "04")
    }

    monkeypatch.setattr(
        business,
        "build_document_provenance",
        lambda *args: deepcopy(provenance),
    )

    result = _assess_document_period(
        document,
        date(2026, 3, 15),
    )

    assert result["temporal_status"] == "not_verifiable"
    assert result["reason"] == "CONFLICTING_DOCUMENT_PERIODS"


def test_refused_salary_exchange(correlation_inputs):
    """Preserve DS5 refusals without creating salary conclusions."""

    result = assess_salary_business_consistency(
        **correlation_inputs
    )

    refused = next(
        item
        for item in result["assessments"]
        if item["ds5_response_status"] == "refus"
    )

    assert refused["salary_debt"] is None

    assert refused["legal_conclusion"] is None

    assert refused["salary_amount_comparison_performed"] is False


def test_empty_salary_collection(correlation_inputs):
    """Support an explicitly empty salary collection."""

    args = deepcopy(correlation_inputs)

    args["ds5_exchanges"] = []

    args["correlation_manifest"]["associations"] = []

    result = assess_salary_business_consistency(**args)

    assert result["salary_exchange_count"] == 0

    assert result["assessments"] == []


@pytest.mark.parametrize(
    "scenario",
    [
        "foreign_case",
        "unknown_subject",
        "missing_association",
        "invalid_salary_contract",
        "unusable_ds3_response",
    ],
)
def test_invalid_sources(correlation_inputs, scenario):
    """Reject invalid source scope or contractual inputs."""

    args = deepcopy(correlation_inputs)

    if scenario == "foreign_case":

        args["correlation_manifest"]["case_id"] = "OTHER"

    elif scenario == "unknown_subject":

        args["correlation_manifest"]["associations"][0][
            "subject_id"
        ] = "UNKNOWN"

    elif scenario == "missing_association":

        args["correlation_manifest"]["associations"].pop()

    elif scenario == "invalid_salary_contract":

        args["ds5_exchanges"][0]["response"][
            "contract_version"
        ] = "INVALID"

    elif scenario == "unusable_ds3_response":

        args["ds3_documents"][0]["response"]["mode"] = "mock"

    with pytest.raises(ValueError):

        assess_salary_business_consistency(**args)


def test_legal_safety(correlation_inputs):
    """Never claim independent professional or legal verification."""

    result = assess_salary_business_consistency(
        **correlation_inputs
    )

    for field in (
        "association_authenticated",
        "employee_role_verified",
        "professional_consistency_verified",
        "temporal_business_consistency_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
    ):

        assert result[field] is False

    assert result["salary_debt"] is None
    assert result["legal_conclusion"] is None

    for item in result["assessments"]:

        assert item["employee_role_verified"] is False

        assert item["professional_consistency_verified"] is False

        assert item["legal_applicability_verified"] is False

        assert item["salary_amount_comparison_performed"] is False

        assert item["salary_debt"] is None

        assert item["legal_conclusion"] is None


def test_determinism_and_isolation(correlation_inputs):
    """Preserve original sources and independent assessment results."""

    snapshot = deepcopy(correlation_inputs)

    first = assess_salary_business_consistency(
        **correlation_inputs
    )

    second = assess_salary_business_consistency(
        **correlation_inputs
    )

    assert first == second

    first["assessments"].clear()

    assert len(second["assessments"]) == 9

    assert correlation_inputs == snapshot
