"""Permanent tests for the trusted DS3 review boundary."""

from copy import deepcopy

import pytest

from src.track_a_legal.tests.test_ds2_ds3_v1_pipeline import (
    pipeline_inputs,
)
from src.track_a_legal.tests.test_v1_ds3_legal_context import (
    context_inputs,
)
from src.track_a_legal.tests.test_v1_ds3_review_integrity import (
    integrity_inputs,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    build_review_integrity_binding,
    canonical_fingerprint,
)
from src.track_a_legal.v1_ds3_review_trust import (
    ReviewTrustError,
    verify_review_trust,
)


def simulated_backend(binding):
    """Test-only backend; never use in production."""

    return {
        "verification_version": (
            "ds4_ds3_review_verification.v1"
        ),
        "binding_sha256": binding["binding_sha256"],
        "verified": True,
        "reviewer_authenticated": True,
        "reviewer_authorized": True,
        "session_valid": True,
        "replay_policy_satisfied": True,
        **{
            field: binding[field]
            for field in (
                "case_id",
                "request_id",
                "review_id",
                "organization_id",
                "user_id",
                "role",
            )
        },
    }


def test_trusted_verification(integrity_inputs):
    """Validate an explicit positive backend decision."""

    snapshot = deepcopy(integrity_inputs)

    result = verify_review_trust(
        integrity_inputs=integrity_inputs,
        verifier=simulated_backend,
    )

    assert result["binding"] == (
        build_review_integrity_binding(**integrity_inputs)
    )

    assert result["confirmation_origin"] == (
        "trusted_backend_verifier"
    )

    for field in (
        "reviewer_authenticated",
        "reviewer_authorized",
        "session_valid",
        "replay_policy_satisfied",
    ):
        assert result[field] is True

    assert result["verification_sha256"] == (
        canonical_fingerprint(result["verification"])
    )

    assert integrity_inputs == snapshot


def test_no_automatic_legal_validation(integrity_inputs):
    """Keep trusted human review separate from legal validation."""

    result = verify_review_trust(
        integrity_inputs=integrity_inputs,
        verifier=simulated_backend,
    )

    assert result["official_authenticity_confirmed"] is False
    assert result["lawyer_validated"] is False
    assert result["legal_conclusion"] is None


@pytest.mark.parametrize(
    "scenario,error",
    [
        ("missing_verifier", "Trusted review verifier required"),
        ("invalid_verifier", "Trusted review verifier required"),
        ("backend_exception", "Trusted review verification failed"),
        ("null_decision", "Invalid trusted verification response"),
        ("invalid_decision_type", "Invalid trusted verification response"),
        ("missing_field", "Invalid trusted verification contract"),
        ("extra_field", "Invalid trusted verification contract"),
        ("wrong_version", "Unsupported review verification version"),
        ("verification_denied", "Trusted review check failed"),
        ("unauthenticated_reviewer", "Trusted review check failed"),
        ("unauthorized_reviewer", "Trusted review check failed"),
        ("expired_session", "Trusted review check failed"),
        ("replay_rejected", "Trusted review check failed"),
        ("numeric_verification", "Trusted review check failed"),
        ("truthy_authentication", "Trusted review check failed"),
        ("invalid_digest_type", "Invalid trusted binding fingerprint"),
        ("invalid_digest_format", "Invalid trusted binding fingerprint"),
        ("different_digest", "Trusted review fingerprint mismatch"),
        ("foreign_case", "Trusted review scope mismatch"),
        ("foreign_request", "Trusted review scope mismatch"),
        ("foreign_review", "Trusted review scope mismatch"),
        ("foreign_organization", "Trusted review scope mismatch"),
        ("foreign_user", "Trusted review scope mismatch"),
        ("foreign_role", "Trusted review scope mismatch"),
        ("injected_authenticity", "Invalid trusted verification contract"),
        ("injected_legal_conclusion", "Invalid trusted verification contract"),
        ("invalid_integrity_inputs", "Invalid documentary integrity binding"),
        ("modified_source_after_verification", "Trusted review fingerprint mismatch"),
    ],
)
def test_reject_untrusted_review(
    integrity_inputs, scenario, error
):
    """Reject missing or inconsistent backend verification."""

    changed = deepcopy(integrity_inputs)

    expected = build_review_integrity_binding(**changed)

    if scenario == "missing_verifier":
        verifier = None

    elif scenario == "invalid_verifier":
        verifier = True

    elif scenario == "invalid_integrity_inputs":

        changed["confirmed_fact_ids"] = []
        verifier = simulated_backend

    elif scenario == "modified_source_after_verification":

        decision = simulated_backend(expected)

        changed["original_facts"][0]["value"] = "999999.000"

        def verifier(binding):
            return deepcopy(decision)

    else:

        def verifier(binding):

            decision = simulated_backend(binding)

            if scenario == "backend_exception":
                raise RuntimeError("Backend unavailable")

            if scenario == "null_decision":
                return None

            if scenario == "invalid_decision_type":
                return True

            invalid_checks = {
                "verification_denied": "verified",
                "unauthenticated_reviewer": "reviewer_authenticated",
                "unauthorized_reviewer": "reviewer_authorized",
                "expired_session": "session_valid",
                "replay_rejected": "replay_policy_satisfied",
            }

            scope_fields = {
                "foreign_case": "case_id",
                "foreign_request": "request_id",
                "foreign_review": "review_id",
                "foreign_organization": "organization_id",
                "foreign_user": "user_id",
                "foreign_role": "role",
            }

            if scenario in invalid_checks:
                decision[invalid_checks[scenario]] = False

            elif scenario in scope_fields:
                decision[scope_fields[scenario]] = "OTHER"

            elif scenario == "missing_field":
                decision.pop("session_valid")

            elif scenario == "extra_field":
                decision["unexpected"] = True

            elif scenario == "wrong_version":
                decision["verification_version"] = "v999"

            elif scenario == "numeric_verification":
                decision["verified"] = 1

            elif scenario == "truthy_authentication":
                decision["reviewer_authenticated"] = "true"

            elif scenario == "invalid_digest_type":
                decision["binding_sha256"] = 123

            elif scenario == "invalid_digest_format":
                decision["binding_sha256"] = "INVALID"

            elif scenario == "different_digest":
                decision["binding_sha256"] = "0" * 64

            elif scenario == "injected_authenticity":
                decision["official_authenticity_confirmed"] = True

            elif scenario == "injected_legal_conclusion":
                decision["legal_conclusion"] = "Unauthorized"

            return decision

    snapshot = deepcopy(changed)

    with pytest.raises(ReviewTrustError, match=error):
        verify_review_trust(
            integrity_inputs=changed,
            verifier=verifier,
        )

    assert changed == snapshot


def test_backend_input_isolation(integrity_inputs):
    """Prevent mutation of the reconstructed integrity binding."""

    expected = build_review_integrity_binding(
        **integrity_inputs
    )

    snapshot = deepcopy(integrity_inputs)

    def mutating_backend(binding):

        decision = simulated_backend(binding)
        binding.clear()

        return decision

    result = verify_review_trust(
        integrity_inputs=integrity_inputs,
        verifier=mutating_backend,
    )

    assert result["binding"] == expected
    assert integrity_inputs == snapshot


def test_backend_decision_isolation(integrity_inputs):
    """Protect backend records from output mutation."""

    expected = build_review_integrity_binding(
        **integrity_inputs
    )

    decision = simulated_backend(expected)

    snapshot = deepcopy(decision)
    original_inputs = deepcopy(integrity_inputs)

    def stored_backend(binding):
        return decision

    result = verify_review_trust(
        integrity_inputs=integrity_inputs,
        verifier=stored_backend,
    )

    result["verification"].clear()
    result["binding"]["confirmed_fact_ids"].clear()

    assert decision == snapshot
    assert integrity_inputs == original_inputs


def test_invalid_binding_never_reaches_backend(integrity_inputs):
    """Reject invalid local data before invoking the backend."""

    changed = deepcopy(integrity_inputs)
    changed["confirmed_fact_ids"] = []

    calls = []

    def verifier(binding):

        calls.append(binding)

        return simulated_backend(binding)

    with pytest.raises(
        ReviewTrustError,
        match="Invalid documentary integrity binding",
    ):
        verify_review_trust(
            integrity_inputs=changed,
            verifier=verifier,
        )

    assert calls == []
