from concurrent.futures import ThreadPoolExecutor
from threading import Event
from typing import Any

import pytest

from src.document_intelligence.extraction.cache import ExtractionCache


def test_cache_reuses_success_but_returns_independent_values() -> None:
    cache = ExtractionCache()
    value = cache.get_or_compute('user-card-prompt', lambda: {'fields': [1]})
    value['fields'].append(2)
    assert cache.get_or_compute('user-card-prompt', lambda: pytest.fail('cache miss')) == {'fields': [1]}
    assert cache.get_or_compute('other-user-card', lambda: {'fields': [3]}) == {'fields': [3]}


def test_errors_are_not_cached() -> None:
    cache = ExtractionCache()
    with pytest.raises(ValueError):
        cache.get_or_compute('key', lambda: int('invalid'))
    assert cache.get_or_compute('key', lambda: 42) == 42


def test_expiration_and_capacity() -> None:
    cache = ExtractionCache(ttl=0)
    assert cache.get_or_compute('key', lambda: 1) == 1
    assert cache.get_or_compute('key', lambda: 2) == 2
    cache = ExtractionCache(capacity=1)
    cache.get_or_compute('first', lambda: 1)
    cache.get_or_compute('second', lambda: 2)
    assert cache.get_or_compute('first', lambda: 3) == 3


def test_concurrent_duplicate_calls_share_one_computation() -> None:
    cache = ExtractionCache()
    entered, release = Event(), Event()
    calls: list[int] = []

    def compute() -> int:
        calls.append(1)
        entered.set()
        assert release.wait(5)
        return 42

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(cache.get_or_compute, 'key', compute)
        assert entered.wait(5)
        second = pool.submit(cache.get_or_compute, 'key', compute)
        release.set()
        assert first.result() == second.result() == 42
    assert len(calls) == 1


@pytest.mark.parametrize("different_scope", [None, "user", "card"])
def test_pipeline_cache_reuses_only_same_actor_and_card(
    monkeypatch: pytest.MonkeyPatch, different_scope: str | None,
) -> None:
    from src.document_intelligence.contract.v2.models import DS3Response
    from src.document_intelligence.evaluation.fictive_documents import DOCS_DIR
    from src.document_intelligence.evaluation.run_gemini_eval import request_for
    from src.document_intelligence.extraction import gemini_call
    from src.document_intelligence.extraction.pipeline import analyze_payslip_pdf
    from src.document_intelligence.tests.test_document_intelligence_gemini import (
        _perfect_client,
    )
    from src.document_intelligence.tests.test_document_intelligence_golden import CASES

    client = _perfect_client("DS3-01")
    monkeypatch.setattr(gemini_call, "_answers", ExtractionCache())  # D115 : cache dans la couche d'appel
    monkeypatch.setattr(gemini_call, "default_client", lambda: client)
    monkeypatch.setenv("DS3_EXTRACTION_CACHE", "1")
    case = CASES["DS3-01"]
    first = request_for(case)
    second = first.model_copy(deep=True)
    second.request_id = "second-request"
    if different_scope == "user":
        second.context.user_id = "another-user"
    elif different_scope == "card":
        second.context.card_id = second.document.card_id = "another-card"
    path = DOCS_DIR / case["requete"]["file_name"]
    one = analyze_payslip_pdf(path, first)
    two = analyze_payslip_pdf(path, second)
    DS3Response.model_validate(one)
    DS3Response.model_validate(two)
    assert one["status"] == two["status"] == "ok"
    assert len(client.calls) == (1 if different_scope is None else 2)
    assert two["request_id"] == "second-request"
    assert two["card_id"] == second.context.card_id
    assert two["citations"]


def _cached_calls(monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], Any]:
    from types import SimpleNamespace

    from src.document_intelligence.extraction import gemini_call

    calls: list[str] = []

    class _Client:
        models = None

        def generate_content(self, **kwargs: object) -> object:
            calls.append(str(kwargs["config"]))
            return SimpleNamespace(text='{"ok": true}', usage_metadata=None, model_version="gemini-3.5-flash")

    client = _Client()
    client.models = client  # type: ignore[assignment]
    monkeypatch.setattr(gemini_call, "_answers", ExtractionCache())
    monkeypatch.setattr(gemini_call, "default_client", lambda: client)
    monkeypatch.setenv("DS3_EXTRACTION_CACHE", "1")
    for name in ("GEMINI_MODEL", "DS3_GEMINI_THINKING", "DS3_GEMINI_TEMPERATURE"):
        monkeypatch.delenv(name, raising=False)
    return calls, gemini_call


SCOPE = ("org", "user", "role", "card", "doc", "ref")


def test_cache_key_distinguishes_type_thinking_and_temperature(monkeypatch: pytest.MonkeyPatch) -> None:
    """Revue DS5 de la PR #126 : même prompt et même portée, mais autre type de document, autre niveau de réflexion
    ou autre température -> nouvel appel ; mêmes réglages -> réponse du cache."""
    calls, gemini_call = _cached_calls(monkeypatch)
    ask = gemini_call.call_gemini
    ask("p", dict, purpose="fiche_de_paie", cache_scope=SCOPE)
    ask("p", dict, purpose="fiche_de_paie", cache_scope=SCOPE)  # cache
    ask("p", dict, purpose="contrat_travail", cache_scope=SCOPE)
    monkeypatch.setenv("DS3_GEMINI_THINKING", "medium")
    ask("p", dict, purpose="fiche_de_paie", cache_scope=SCOPE)
    monkeypatch.setenv("DS3_GEMINI_TEMPERATURE", "1.0")
    ask("p", dict, purpose="fiche_de_paie", cache_scope=SCOPE)
    assert len(calls) == 4


def test_cached_answer_is_traced(monkeypatch: pytest.MonkeyPatch) -> None:
    """Une réponse servie depuis le cache apparaît dans la trace (cached, aucun jeton, coût 0) : les bilans de temps
    et de coût la comptent à part."""
    calls, gemini_call = _cached_calls(monkeypatch)
    with gemini_call.collect_traces() as traces:
        gemini_call.call_gemini("p", dict, purpose="facture", cache_scope=SCOPE)
        gemini_call.call_gemini("p", dict, purpose="facture", cache_scope=SCOPE)
    assert len(calls) == 1
    assert [(t.cached, t.attempt, t.ok) for t in traces] == [(False, 1, True), (True, 0, True)]
    assert traces[1].cost_usd == 0.0 and traces[1].prompt_tokens is None


def test_cache_can_be_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    calls, gemini_call = _cached_calls(monkeypatch)
    monkeypatch.setenv("DS3_EXTRACTION_CACHE", "0")
    gemini_call.call_gemini("p", dict, purpose="facture", cache_scope=SCOPE)
    gemini_call.call_gemini("p", dict, purpose="facture", cache_scope=SCOPE)
    assert len(calls) == 2
