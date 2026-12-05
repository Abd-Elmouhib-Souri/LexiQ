"""Permanent qualification of independent DS2 retrieval authorization."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_v1_e2e_ds2_retrieval import (
    retrieval_inputs,
)

from src.track_a_legal.v1_e2e_ds2_authorization import (
    authorize_ds2_retrieval,
    DS2AuthorizationError,
)

from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


@pytest.fixture
def authorization_inputs(retrieval_inputs):
    """Store authorization references before any source mutation."""

    args, _ = deepcopy(retrieval_inputs)

    request = args["ds4_request"]
    retrieval = args["ds2_request"]

    request["legal_sources"] = []

    request["reference_date"] = "2026-03-01"
    retrieval["reference_date"] = "2026-03-01"

    decision = {
        "authorization_version": (
            "ds4_ds2_retrieval_authorization.v1"
        ),
        "case_id": request["case_id"],
        "request_id": request["request_id"],
        "ds2_request_id": retrieval["request_id"],
        "actor_authenticated": True,
        "actor_authorized": True,
        "authorization_current": True,
        "retrieval_scope_authorized": True,
        "expected_ds4_request_sha256": (
            canonical_fingerprint(request)
        ),
        "expected_ds2_request_sha256": (
            canonical_fingerprint(retrieval)
        ),
    }

    return args, decision


def make_provider(decision, calls=None):
    """Return an independently stored test authorization."""

    reference = deepcopy(decision)

    def provider(**scope):

        if calls is not None:
            calls.append(deepcopy(scope))

        return deepcopy(reference)

    return provider


def authorize(args, decision, calls=None):
    """Execute the authorization boundary."""

    return authorize_ds2_retrieval(
        **args,
        authorization_provider=make_provider(
            decision,
            calls,
        ),
    )


def test_successful_authorization(authorization_inputs):
    """Authorize an exact independently stored request pair."""

    args, decision = authorization_inputs

    result = authorize(args, decision)

    assert result["resolution_version"] == (
        "ds4_ds2_authorization_resolution.v1"
    )

    for field in (
        "backend_trust_checks_passed",
        "retrieval_scope_authorized",
        "independent_reference_matched",
        "request_contracts_validated",
        "reference_dates_consistent",
        "explicit_reference_date_available",
    ):

        assert result[field] is True

    assert result["ds4_request_sha256"] == (
        decision["expected_ds4_request_sha256"]
    )

    assert result["ds2_request_sha256"] == (
        decision["expected_ds2_request_sha256"]
    )

    assert result["authorization_origin"] == (
        "configured_backend_provider"
    )


def test_provider_receives_only_scope(authorization_inputs):
    """Never forward private source content to construct approval."""

    args, decision = authorization_inputs

    calls = []

    authorize(args, decision, calls)

    assert calls == [{
        "case_id": args["ds4_request"]["case_id"],
        "request_id": args["ds4_request"]["request_id"],
        "ds2_request_id": args["ds2_request"]["request_id"],
    }]


def test_legal_safety(authorization_inputs):
    """Authorization alone must not imply retrieval or legal proof."""

    args, decision = authorization_inputs

    result = authorize(args, decision)

    for field in (
        "retrieval_execution_performed",
        "legal_applicability_verified",
        "official_authenticity_confirmed",
        "lawyer_validated",
    ):

        assert result[field] is False

    assert result["legal_conclusion"] is None


def test_missing_reference_dates(authorization_inputs):
    """Preserve explicitly unavailable reference dates."""

    args, decision = deepcopy(authorization_inputs)

    args["ds4_request"]["reference_date"] = None
    args["ds2_request"]["reference_date"] = None

    # Create a separate authorized test scenario.
    decision["expected_ds4_request_sha256"] = (
        canonical_fingerprint(args["ds4_request"])
    )

    decision["expected_ds2_request_sha256"] = (
        canonical_fingerprint(args["ds2_request"])
    )

    result = authorize(args, decision)

    assert result["reference_dates_consistent"] is True

    assert result["explicit_reference_date_available"] is False


@pytest.mark.parametrize(
    "provider",
    [None, True, "invalid"],
)
def test_missing_authorization_provider(
    authorization_inputs, provider
):
    """Require trusted application configuration."""

    args, _ = authorization_inputs

    with pytest.raises(DS2AuthorizationError):

        authorize_ds2_retrieval(
            **args,
            authorization_provider=provider,
        )


@pytest.mark.parametrize(
    "scenario",
    [
        "invalid_ds4_type",
        "invalid_ds2_type",
        "invalid_ds4_contract",
        "invalid_ds2_contract",
        "missing_case_id",
        "missing_ds4_request_id",
        "missing_ds2_request_id",
        "missing_query",
        "blank_query",
        "invalid_date",
        "different_dates",
        "missing_ds2_date",
        "missing_ds4_date",
        "invalid_top_k",
        "invalid_language",
        "preexisting_legal_sources",
    ],
)
def test_invalid_requests_before_backend(
    authorization_inputs, scenario
):
    """Reject invalid contracts before requesting authorization."""

    args, decision = deepcopy(authorization_inputs)

    request = args["ds4_request"]
    retrieval = args["ds2_request"]

    if scenario == "invalid_ds4_type":
        args["ds4_request"] = []

    elif scenario == "invalid_ds2_type":
        args["ds2_request"] = None

    elif scenario == "invalid_ds4_contract":
        request["contract_version"] = "INVALID"

    elif scenario == "invalid_ds2_contract":
        retrieval["contract_version"] = "INVALID"

    elif scenario == "missing_case_id":
        request.pop("case_id")

    elif scenario == "missing_ds4_request_id":
        request.pop("request_id")

    elif scenario == "missing_ds2_request_id":
        retrieval.pop("request_id")

    elif scenario == "missing_query":
        retrieval.pop("query")

    elif scenario == "blank_query":
        retrieval["query"] = "   "

    elif scenario == "invalid_date":
        retrieval["reference_date"] = "2026-02-30"

    elif scenario == "different_dates":
        retrieval["reference_date"] = "2026-04-01"

    elif scenario == "missing_ds2_date":
        retrieval["reference_date"] = None

    elif scenario == "missing_ds4_date":
        request["reference_date"] = None

    elif scenario == "invalid_top_k":
        retrieval["top_k"] = 999

    elif scenario == "invalid_language":
        retrieval["lang"] = "INVALID"

    elif scenario == "preexisting_legal_sources":
        request["legal_sources"] = [
            {"article_id": "UNCONTROLLED"}
        ]

    calls = []

    with pytest.raises(ValueError):

        authorize(args, decision, calls)

    assert calls == []


@pytest.mark.parametrize(
    "scenario",
    [
        "invalid_response",
        "invalid_version",
        "missing_field",
        "unexpected_field",
        "unauthenticated_actor",
        "unauthorized_actor",
        "expired_authorization",
        "scope_denied",
        "numeric_authentication",
        "numeric_authorization",
        "numeric_current_indicator",
        "numeric_scope_indicator",
        "foreign_case",
        "foreign_ds4_request",
        "foreign_ds2_request",
    ],
)
def test_invalid_backend_decisions(
    authorization_inputs, scenario
):
    """Reject untrusted or incorrectly scoped backend decisions."""

    args, decision = deepcopy(authorization_inputs)

    if scenario == "invalid_response":
        decision = []

    elif scenario == "invalid_version":
        decision["authorization_version"] = "INVALID"

    elif scenario == "missing_field":
        decision.pop("expected_ds2_request_sha256")

    elif scenario == "unexpected_field":
        decision["unexpected"] = True

    elif scenario == "unauthenticated_actor":
        decision["actor_authenticated"] = False

    elif scenario == "unauthorized_actor":
        decision["actor_authorized"] = False

    elif scenario == "expired_authorization":
        decision["authorization_current"] = False

    elif scenario == "scope_denied":
        decision["retrieval_scope_authorized"] = False

    elif scenario == "numeric_authentication":
        decision["actor_authenticated"] = 1

    elif scenario == "numeric_authorization":
        decision["actor_authorized"] = 1

    elif scenario == "numeric_current_indicator":
        decision["authorization_current"] = 1

    elif scenario == "numeric_scope_indicator":
        decision["retrieval_scope_authorized"] = 1

    elif scenario == "foreign_case":
        decision["case_id"] = "OTHER"

    elif scenario == "foreign_ds4_request":
        decision["request_id"] = "OTHER"

    elif scenario == "foreign_ds2_request":
        decision["ds2_request_id"] = "OTHER"

    calls = []

    with pytest.raises(DS2AuthorizationError):

        authorize(args, decision, calls)

    assert len(calls) == 1


@pytest.mark.parametrize(
    "field",
    [
        "expected_ds4_request_sha256",
        "expected_ds2_request_sha256",
    ],
)
@pytest.mark.parametrize(
    "value",
    [None, 123, "a" * 63, "z" * 64, "A" * 64],
)
def test_invalid_fingerprint_formats(
    authorization_inputs, field, value
):
    """Require exact lowercase SHA-256 references."""

    args, decision = deepcopy(authorization_inputs)

    decision[field] = value

    with pytest.raises(
        DS2AuthorizationError,
        match="Invalid .* authorization fingerprint",
    ):

        authorize(args, decision)



from src.track_a_legal.v1_e2e_ds2_authorization import (
    _DS2_VALIDATOR,
    _DS4_VALIDATOR,
)


@pytest.mark.parametrize(
    "scenario",
    [
        "modified_query",
        "modified_language",
        "modified_top_k",
        "modified_sector",
        "modified_category",
        "modified_both_reference_dates",
        "modified_ds4_language",
        "modified_ds4_party",
    ],
)
def test_valid_but_unauthorized_requests(
    authorization_inputs, scenario
):
    """Reject schema-valid changes against fixed authorization."""

    args, decision = deepcopy(authorization_inputs)

    request = args["ds4_request"]
    retrieval = args["ds2_request"]

    expected = "DS2 authorization fingerprint mismatch"

    if scenario == "modified_query":

        retrieval["query"] += " Recherche supplementaire."

    elif scenario == "modified_language":

        retrieval["lang"] = (
            "ar" if retrieval["lang"] == "fr" else "fr"
        )

    elif scenario == "modified_top_k":

        retrieval["top_k"] = (
            20 if retrieval.get("top_k") != 20 else 10
        )

    elif scenario == "modified_sector":

        retrieval["sector"] = "AGENCES_VOYAGES"

    elif scenario == "modified_category":
        # Use the official DS2 worker category field.
        original_category = retrieval.get("worker_category")

        retrieval["worker_category"] = (
            "execution"
            if original_category != "execution"
            else "cadre"
        )

        # Verify contract validity before testing authorization.
        assert _DS2_VALIDATOR.is_valid(retrieval)

        # Preserve the independent authorization fingerprint.
        assert canonical_fingerprint(retrieval) != (
            decision["expected_ds2_request_sha256"]
        )

        print(
            "VALID WORKER CATEGORY:",
            retrieval["worker_category"],
        )

    elif scenario == "modified_both_reference_dates":

        request["reference_date"] = "2026-04-01"
        retrieval["reference_date"] = "2026-04-01"

        expected = "DS4 authorization fingerprint mismatch"

    elif scenario == "modified_ds4_language":

        request["lang"] = (
            "ar" if request["lang"] == "fr" else "fr"
        )

        expected = "DS4 authorization fingerprint mismatch"

    elif scenario == "modified_ds4_party":

        # Support the historical fixture with an empty party collection.
        if request["parties"]:

            request["parties"][0]["name"] += " MODIFIED"

        else:

            request["parties"].append({
                "party_id": "PARTY-TEST-657",
                "name": "Synthetic unauthorized party",
                "role": "employee",
            })

        assert _DS4_VALIDATOR.is_valid(request)

        assert canonical_fingerprint(request) != (
            decision["expected_ds4_request_sha256"]
        )

        expected = "DS4 authorization fingerprint mismatch"

        print("VALID UNAUTHORIZED PARTY MUTATION: CONFIRMED")

    calls = []

    with pytest.raises(
        DS2AuthorizationError,
        match=expected,
    ):

        authorize(args, decision, calls)

    assert len(calls) == 1


def test_backend_failure(authorization_inputs):
    """Fail closed if authorization retrieval is unavailable."""

    args, _ = authorization_inputs

    calls = []

    def failing_provider(**scope):

        calls.append(deepcopy(scope))

        raise RuntimeError("Backend unavailable.")

    with pytest.raises(
        DS2AuthorizationError,
        match="Trusted DS2 authorization retrieval failed",
    ):

        authorize_ds2_retrieval(
            **args,
            authorization_provider=failing_provider,
        )

    assert len(calls) == 1


def test_snapshot_before_backend_call(authorization_inputs):
    """Isolate authorized inputs from external mutations."""

    args, decision = deepcopy(authorization_inputs)

    def mutating_provider(**scope):

        args["ds2_request"]["query"] = "MODIFIED"

        args["ds4_request"]["parties"].clear()

        return deepcopy(decision)

    result = authorize_ds2_retrieval(
        **args,
        authorization_provider=mutating_provider,
    )

    assert result["independent_reference_matched"] is True

    assert result["ds2_request_sha256"] == (
        decision["expected_ds2_request_sha256"]
    )


def test_input_output_isolation(authorization_inputs):
    """Protect original sources and independent references."""

    args, decision = authorization_inputs

    snapshot = deepcopy(authorization_inputs)

    result = authorize(args, decision)

    result["ds2_request_sha256"] = "MODIFIED"

    assert authorization_inputs == snapshot


def test_deterministic_authorization(authorization_inputs):
    """Produce stable results for identical authorized sources."""

    args, decision = authorization_inputs

    first = authorize(args, decision)
    second = authorize(args, decision)

    assert first == second
