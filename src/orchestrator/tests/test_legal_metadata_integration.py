"""DS1/DS4 integration with the official enriched DS2 schema, never a LIVE call."""

from copy import deepcopy

import pytest

from src.orchestrator.legal_retrieval_adapter import LegalRetrievalAdapter
from src.orchestrator.tool_contracts import ToolContractError
from src.orchestrator.tests.test_case_integration import setup_flow, prepare
from src.orchestrator.tests.test_legal_retrieval_adapter import PAYLOAD
from src.track_a_legal import v1_ds2_adapter


@pytest.mark.parametrize('metadata', [
    {'doc_kind': 'article', 'citable': True, 'effective_from_origin': 'override:hypothese:D84', 'sector': None},
    {'doc_kind': 'pointeur', 'citable': False, 'effective_from_origin': None, 'sector': 'construction_metallique'},
    {'doc_kind': 'pointeur', 'citable': True},
    {'citable': False},
    {},
])
def test_confirmed_case_keeps_metadata_and_exclusion_diagnostics(setup_flow, metadata):
    flow, _, common, _ = setup_flow
    original_handler = flow.ds2
    snapshots = []

    def ds2(request, *, live):
        response = original_handler(request, live=live)
        for article in response['results']:
            article.update(metadata)
        snapshots.append(deepcopy(response))
        return response

    flow.ds2 = ds2
    review = prepare(setup_flow)
    result = flow.complete(**common, review_id=review['review_id'],
                           confirmed_fact_ids=[next(f['fact_id'] for f in review['facts'] if f['selectable'])],
                           confirm_document_link=True)
    assert result['analysis']['legal_conclusion'] is None
    assert len(snapshots) == 1
    assert len(result['legal_sources']) == len(snapshots[0]['results'])
    for source, original in zip(result['legal_sources'], snapshots[0]['results']):
        for key in ('doc_kind', 'citable', 'effective_from_origin', 'sector'):
            assert (key in source) == (key in original)
            if key in original:
                assert source[key] == original[key]
    excluded = metadata.get('citable') is False or metadata.get('doc_kind') == 'pointeur'
    if excluded:
        assert result['final_citations'] == []
        assert any('CITABLE' in item['reason'] or 'POINTER' in item['reason']
                   for item in result['analysis']['uncertain_information'])


@pytest.mark.parametrize('metadata', [{'doc_kind': 'pointeur'}, {'citable': False}, {'doc_kind': 'pointeur', 'citable': True}])
def test_direct_search_does_not_expose_non_citable_source(metadata):
    with pytest.raises(ToolContractError, match='non-citable'):
        LegalRetrievalAdapter(lambda _: {
            'status': 'ok', 'results': [{'article_id': 'PTR-1', **metadata}],
            'citations': [{'source_file': 'source.pdf', 'page': 1}],
        })(PAYLOAD)


@pytest.mark.parametrize('metadata', [{}, {'doc_kind': None, 'citable': None, 'effective_from_origin': None, 'sector': None}])
def test_direct_adapter_preserves_absent_and_explicit_null_without_defaults(metadata):
    article = {'article_id': 'ART-1', **metadata}
    result = LegalRetrievalAdapter(lambda _: {
        'status': 'ok', 'results': [deepcopy(article)],
        'citations': [{'source_file': 'source.pdf', 'page': 1}],
    })(PAYLOAD)
    assert result['data']['results'] == [article]


@pytest.mark.parametrize('metadata', [
    {'doc_kind': None},
    {'citable': None},
    {'doc_kind': 'invalid'},
    {'citable': 'true'},
    {'effective_from_origin': 123},
    {'sector': 123},
])
def test_official_ds2_schema_is_not_bypassed(setup_flow, metadata):
    flow, _, common, _ = setup_flow
    original_handler = flow.ds2

    def ds2(request, *, live):
        response = original_handler(request, live=live)
        response['results'][0].update(metadata)
        return response

    flow.ds2 = ds2
    review = prepare(setup_flow)
    with pytest.raises(ValueError, match='Invalid DS2 response'):
        flow.complete(**common, review_id=review['review_id'],
                      confirmed_fact_ids=[next(f['fact_id'] for f in review['facts'] if f['selectable'])],
                      confirm_document_link=True)
