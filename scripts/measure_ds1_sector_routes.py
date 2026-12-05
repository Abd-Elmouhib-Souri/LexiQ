"""Mesurer la détection sectorielle via chat et le vrai dispatcher DS1/DS5."""

import argparse
from pathlib import Path
import json
import subprocess
import sys

# Permet de rejouer le même protocole depuis un worktree historique.
ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))

from src.orchestrator.hybrid_dispatcher import HybridSpecialistDispatcher
from src.orchestrator.web_app import chat
from src.orchestrator.track_b_prompt import extract_track_b_prompt


def measure(catalog):
    sectors = [s for s in catalog['sectors'] if s['ds5_status'] == 'actif']
    results = []
    for sector in sectors:
        for lang in ('fr', 'ar'):
            label = sector['label_' + lang]
            question = (f"Calcule le salaire de base : {label}, catégorie 3, 3.5 ans d'ancienneté, au 2026-03-01."
                        if lang == 'fr' else
                        f'احسب الأجر الأساسي في قطاع {label} الصنف 3 ثلاث سنوات ونصف أقدمية بتاريخ 2026-03-01')
            captured = []
            dispatcher = HybridSpecialistDispatcher()

            def execute(payload):
                captured.append(payload)
                return dispatcher(payload)

            response = chat({'message': question, 'language': lang, 'card_id': 'company-demo-001'}, dispatcher=execute)
            request = captured[0].get('params', {}).get('track_b_request', {}) if captured else {}
            detected = request.get('params', {}).get('secteur')
            results.append({'language': lang, 'label': label, 'question': question,
                            'expected_ds5_code': sector['ds5_code'], 'detected_ds5_code': detected,
                            'matched': detected == sector['ds5_code'],
                            'extracted_ds5_code': extract_track_b_prompt(question).params.get('secteur'),
                            'sector_detected': extract_track_b_prompt(question).params.get('secteur') == sector['ds5_code'],
                            'user_status': response['user_response']['status'],
                            'route': response['route'], 'ds5_called': bool(request)})
    short_forms = []
    for label in ('minoterie', 'clinique', 'صنع الأحذية', 'bois', 'المعادن'):
        question = f"Calcule le salaire de base : {label}, catégorie 3, 3.5 ans d'ancienneté, au 2026-03-01."
        response = chat({'message': question, 'language': 'fr', 'card_id': 'company-demo-001'})
        short_forms.append({'wording': label, 'question': question,
                            'detected_sector': extract_track_b_prompt(question).params.get('secteur'),
                            'user_status': response['user_response']['status']})
    return {'tested_revision': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
            'protocol': 'chat -> StateMachine -> dispatcher réel -> Track B local ; libellés complets FR/AR',
            'active_sectors': len(sectors),
            'sector_detection': {lang: sum(r['sector_detected'] for r in results if r['language'] == lang) for lang in ('fr', 'ar')},
            'matches': {lang: sum(r['matched'] for r in results if r['language'] == lang) for lang in ('fr', 'ar')},
            'short_forms': short_forms,
            'note': 'Mesure de détection et du code transmis, pas 54 calculs réussis. Aucun paramètre de secteur injecté ; identité et carte de démonstration.',
            'results': results}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, default=ROOT / 'src/shared/sectors/sectors.v0.json')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = measure(json.loads(args.catalog.read_text(encoding='utf-8')))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('tested_revision', 'active_sectors', 'sector_detection', 'matches')}, ensure_ascii=False))
