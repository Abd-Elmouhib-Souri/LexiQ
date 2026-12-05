"""Recette locale DS2 LIVE et inventaire DS1, sans modifier D21/D30."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.legal_retrieval.contract.handler import handle, validation_errors
from src.legal_retrieval.corpus.store import load_store
from src.orchestrator.legal_retrieval_prompt import extract_legal_prompt
from src.orchestrator.sector_mapping import resolve_active_ds5_sector


def read(relative):
    return json.loads((ROOT / relative).read_text(encoding='utf-8'))


def classify_d30_coverage(registry, table):
    """D74/#105 : deux conventions-cadres sans grille, pas des manques DS5."""
    frameworks = {s['ds2_code'] for s in registry
                  if s['source_id'] in {'CC-CADRE', 'CC-CADRE-AGRICOLE'}}
    codes = {s['ds2_code'] for s in registry}
    present = {s['ds2_code'] for s in table}
    return {'missing_d30_codes': sorted(codes - frameworks - present),
            'framework_codes_without_salary_grid': sorted(frameworks),
            'd30_eligible_sector_count': len(codes - frameworks),
            'classification_reference': 'D74, Mise à jour DS5, PR #105'}


def run(output):
    output.mkdir(parents=True, exist_ok=True)
    registry = read('src/legal_retrieval/corpus/archive_sources.v0.json')['sources']
    vocabulary = read('data/mock_cards/legal_retrieval_vocabulary.v0.json')['sectors']
    table = read('src/shared/sectors/sectors.v0.json')['sectors']
    corpus = [json.loads(line) for line in (ROOT / 'data/processed/legal_corpus/legal_articles.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    store = load_store()
    if store is None:
        raise RuntimeError('Corpus LIVE absent : aucun fallback mock autorisé pour cette recette')
    if store.folder.resolve() != (ROOT / 'data/processed/legal_corpus').resolve():
        raise RuntimeError('DS2_CORPUS_DIR ne désigne pas le corpus versionné de cette recette')
    summaries = []
    for number in (23, 26):
        request = {'contract_version': 'legal_retrieval.v0', 'request_id': f'REQ-DS1-POST-C-ART-{number}',
                   'query': f'الفصل {number}', 'lang': 'ar', 'sector': 'construction_metallique',
                   'worker_category': None, 'reference_date': '2026-03-01', 'top_k': 3}
        response = handle(request, live=True)
        if response.get('mode') != 'live' or response['status'] != 'ok' or validation_errors(response, 'search_response'):
            raise RuntimeError(f'Recette article {number} non conforme ou non LIVE')
        results = response['results']
        if not any(r['source_id'] == 'CCS-CONSTRUCTION-METALLIQUE' and str(r['article_number']) == str(number) for r in results):
            raise RuntimeError(f'Article sectoriel {number} absent')
        if any(r.get('citable') is not True or r.get('doc_kind') == 'pointeur' for r in results):
            raise RuntimeError('Source non citable exposée')
        paths = {}
        for label, data in [('request', request), ('response', response)]:
            path = output / f'article_{number}_{label}.json'
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            paths[label + '_sha256'] = sha256(path.read_bytes()).hexdigest()
        summaries.append({'article': number, 'mode': response['mode'], **paths,
                          'results': [{key: r.get(key) for key in ('article_id', 'source_id', 'sector', 'doc_kind', 'citable', 'page', 'effective_from', 'effective_from_origin', 'status')}
                                      for r in results]})
    metal = [r for r in corpus if r['source_id'] == 'CCS-CONSTRUCTION-METALLIQUE']
    registry_codes = {s['ds2_code'] for s in registry}
    report = {'reference_date': '2026-03-01', 'reference_date_role': 'Période du scénario synthétique, pas validation d’applicabilité',
              'recipe_script_sha256': sha256(Path(__file__).read_bytes()).hexdigest(),
              'tested_revision': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
              'registry_entries': len(registry), 'corpus_documents': len(corpus),
              'corpus_sources': len({r['source_id'] for r in corpus}),
              'vocabulary_entries': len(vocabulary), 'd30_entries': len(table),
              'missing_vocabulary_codes': sorted(registry_codes - {s['code'] for s in vocabulary}),
              **classify_d30_coverage(registry, table),
              'routing': {'ds2': extract_legal_prompt('construction métallique').sector,
                          'ds5': resolve_active_ds5_sector('construction métallique'),
                          'ambiguous_metallurgie': extract_legal_prompt('métallurgie').sector_ambiguous},
              'framework': {'source_id': 'CC-CADRE', 'corpus_sector': None,
                            'note': 'Transversale ; ne pas imposer un total de 56 secteurs routables.'},
              'metal_documents': len(metal), 'metal_status_counts': dict(Counter(r['status'] for r in metal)),
              'metal_source_digest_sha256': sorted({r.get('source_digest_sha256') for r in metal}),
              'digest_artifact': 'condense_json_ingestion', 'pdf_integrity_verified': False,
              'condense_bytes_rehashed': False,
              'artifact_note': 'Empreinte déclarée du condensé relevée dans le corpus ; ni condensé original ni PDF vérifiés par cette recette.',
              'files_sha256': {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in (
                  'data/processed/legal_corpus/legal_articles.jsonl', 'data/processed/legal_corpus/legal_sources.json',
                  'data/mock_cards/legal_retrieval_vocabulary.v0.json', 'src/shared/sectors/sectors.v0.json',
                  'data/mock_cards/schemas/legal_retrieval_search_response.v0.schema.json')},
              'executions': summaries, 'legal_conclusion': None, 'lawyer_validated': False}
    (output / 'manifest.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return report


if __name__ == '__main__':
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'tmp/post_stage_c_2026_11_29'
    result = run(target)
    print(json.dumps({key: result[key] for key in ('tested_revision', 'registry_entries', 'corpus_documents', 'vocabulary_entries', 'd30_entries', 'routing', 'metal_status_counts')}, ensure_ascii=False))
    print('Originaux et manifeste conservés localement :', target)
