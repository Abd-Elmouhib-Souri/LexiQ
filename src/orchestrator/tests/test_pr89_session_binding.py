from copy import deepcopy
from dataclasses import replace
from time import time

import pytest

from src.orchestrator.case_integration import CaseIntegrationWorkflow

from src.orchestrator.strict_ds4_backend import (
    AuthenticatedSession,
    BackendTrustError,
)

from src.orchestrator.tests.test_conditional_payroll import dossier


@pytest.fixture
def authenticated_dossier(tmp_path, monkeypatch):
    # Creer une revue authentifiee des sa preparation.
    original_prepare = CaseIntegrationWorkflow.prepare
    captured = {}

    def prepare(self, **kwargs):
        session = AuthenticatedSession(
            actor=kwargs["actor"],
            session_id="pr89-initial-session",
            expires_at=time() + 600,
        )

        captured["session"] = session

        return original_prepare(
            self,
            **kwargs,
            authenticated_session=session,
        )

    with monkeypatch.context() as patch:
        patch.setattr(
            CaseIntegrationWorkflow,
            "prepare",
            prepare,
        )

        flow, args, calls = dossier.__wrapped__(tmp_path)

    return flow, args, calls, captured["session"]


def test_original_session_accepted(authenticated_dossier):
    flow, args, calls, session = authenticated_dossier

    before = deepcopy(calls)

    result = flow.prepare_payroll_comparisons(
        **args,
        authenticated_session=session,
    )

    assert len(result["comparisons"]) == 2
    assert calls == before

    # La preparation ne doit pas transmettre le groupe.
    for comparison in result["comparisons"]:
        for prime in comparison["request"]["params"]["primes_imprimees"]:
            if prime["code"] == "prime_transport":
                assert "groupe" not in prime


@pytest.mark.parametrize("mutation", [
    "session_omitted",
    "different_session",
    "expired_session",
    "different_actor",
])
def test_invalid_session_rejected(
    authenticated_dossier, mutation
):
    flow, args, calls, session = authenticated_dossier

    if mutation == "session_omitted":
        session = None

    elif mutation == "different_session":
        session = replace(
            session,
            session_id="foreign-session",
        )

    elif mutation == "expired_session":
        session = replace(
            session,
            expires_at=time() - 1,
        )

    elif mutation == "different_actor":
        session = replace(
            session,
            actor=replace(
                session.actor,
                user_id="foreign-user",
            ),
        )

    before_calls = deepcopy(calls)
    before_review = deepcopy(
        flow._sessions[args["review_id"]]
    )

    with pytest.raises(BackendTrustError):
        flow.prepare_payroll_comparisons(
            **args,
            authenticated_session=session,
        )

    assert calls == before_calls
    assert flow._sessions[args["review_id"]] == before_review


def test_legacy_review_cannot_gain_authenticated_trust(dossier):
    flow, args, calls = dossier

    session = AuthenticatedSession(
        actor=args["actor"],
        session_id="new-session",
        expires_at=time() + 600,
    )

    before = deepcopy(calls)

    with pytest.raises(BackendTrustError):
        flow.prepare_payroll_comparisons(
            **args,
            authenticated_session=session,
        )

    assert calls == before


def test_legacy_declared_flow_preserved(dossier):
    flow, args, calls = dossier

    before = deepcopy(calls)

    result = flow.prepare_payroll_comparisons(**args)

    assert len(result["comparisons"]) == 2
    assert calls == before
