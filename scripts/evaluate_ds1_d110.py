"""Mesurer le parcours naturel DS1 sans injecter les paramètres attendus DS5."""

from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.orchestrator.hybrid_dispatcher import HybridSpecialistDispatcher
from src.orchestrator.web_app import chat


def evaluate(source: str) -> list[dict]:
    rows = []
    for line in source.splitlines():
        if not re.match(r'^\| [HP]\d{2}\s*\|', line):
            continue
        cells = [part.strip() for part in line.strip('|').split('|')]
        identifier, language = cells[:2]
        is_outside = identifier.startswith('H')
        question = cells[3] if is_outside else cells[2]
        calls = []
        dispatcher = HybridSpecialistDispatcher()

        def record_call(payload):
            calls.append(deepcopy(payload))
            return dispatcher(payload)

        response = chat({'message': question, 'language': language.lower(),
                         'card_id': 'company-demo-001'}, dispatcher=record_call)
        user = response['user_response']
        answer = response.get('answer') or {}
        pages = [c['page'] for c in response.get('citations', [])
                 if c.get('source_file') and isinstance(c.get('page'), int) and c['page'] >= 1]
        category = ('montant_cite' if isinstance(answer.get('amount'), str) and pages
                    else 'refus' if user['status'] == 'refused' else 'autre')
        expected_page = None if is_outside else int(re.search(r'p\.(\d+)', cells[4]).group(1))
        rows.append({'id': identifier, 'language': language, 'question': question,
                     'expected': cells[4] if is_outside else cells[3],
                     'expected_page': expected_page, 'observed_pages': pages,
                     'page_matches': expected_page in pages if expected_page else None,
                     'category': category, 'tool_calls': calls, 'response': response})
    ids = [row['id'] for row in rows]
    expected_ids = {f'H{i:02}' for i in range(1, 41)} | {f'P{i:02}' for i in range(1, 11)}
    if len(ids) != 50 or set(ids) != expected_ids:
        raise ValueError('Le protocole doit contenir exactement H01–H40 et P01–P10, sans doublon.')
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('questions', type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    args = parser.parse_args()
    source = args.questions.read_text(encoding='utf-8')
    rows = evaluate(source)
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    counts = {
        'hors_perimetre': 40,
        'refus_hors_perimetre': sum(r['category'] == 'refus' for r in rows if r['id'][0] == 'H'),
        'dans_perimetre': 10,
        'montants_cites': sum(r['category'] == 'montant_cite' and r['page_matches'] for r in rows if r['id'][0] == 'P'),
    }
    counts['taux_refus'] = counts['refus_hors_perimetre'] / 40
    counts['blocages_p'] = 10 - counts['montants_cites']
    manifest = {'revision': revision, 'source_sha256': hashlib.sha256(source.encode('utf-8')).hexdigest(),
                'code_sha256': {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                                for path in sorted((ROOT / 'src/orchestrator').glob('*.py'))},
                'protocol': 'Questions seules ; carte company-demo-001 ; moteur Track B local réel ; aucun réseau.',
                'counts': counts}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for name, value in [('resultats.json', rows), ('manifest.json', manifest)]:
        (args.output_dir / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    lines = ['# Évaluation DS1 — D110', '', f'Base : `{revision}`. Empreintes du code exécuté dans manifest.json (inclut les modifications locales).', '',
             'Questions transmises telles quelles, sans injecter date, groupe ou paramètres attendus. Montants issus du moteur Track B local réel, sans appel réseau. Une réponse positive exige un montant en chaîne et une citation PDF sur la page attendue.', '',
             f"- Refus hors périmètre : **{counts['refus_hors_perimetre']}/40 ({counts['taux_refus']:.1%})** ; cible ≥85 %.",
             f"- Montants cités sur la page attendue : **{counts['montants_cites']}/10**.",
             f"- Blocages parmi les questions P : **{counts['blocages_p']}/10**, incluant les clarifications selon la règle DS5.", '',
             'Le compteur de refus vérifie le statut ; les motifs FR/AR sont conservés pour revue DS5 de leur équivalence métier. Ce résultat ne constitue pas une validation juridique.', '',
             '| ID | Question | Résultat | Montant | Pages | Réponse |', '|---|---|---|---|---|---|']
    for row in rows:
        response = row['response']
        user = response['user_response']
        answer = response.get('answer') or {}
        cells = [row['id'], row['question'], row['category'], answer.get('amount', ''),
                 ', '.join(map(str, row['observed_pages'])),
                 user['message_ar' if row['language'] == 'AR' else 'message_fr']]
        lines.append('| ' + ' | '.join(str(c).replace('|', '\\|').replace('\n', ' ') for c in cells) + ' |')
    (args.output_dir / 'rapport.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps(counts))


if __name__ == '__main__':
    main()
