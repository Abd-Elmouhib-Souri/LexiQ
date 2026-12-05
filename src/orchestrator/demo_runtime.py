"""Préparation locale explicite : aucun téléchargement, secret imprimé ou fallback DS2."""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import re
import sys
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as installed_version
from pathlib import Path

PATH_SETTINGS = ('DS2_CORPUS_DIR', 'DS2_DENSE_DIR', 'DS2_RERANK_ONNX_DIR',
                 'DS3_STORAGE_ROOT', 'DS3_CACHE_DIR', 'HF_HOME', 'HF_HUB_CACHE', 'PADDLE_PDX_CACHE_HOME')
OCR_OPTIONS = ('DS3_OCR_CHIFFRES_FT', 'DS3_OCR_COLONNES', 'DS3_OCR_PRETRAITEMENT', 'DS3_OCR_TABLEAUX')


def _inside_checkout(path: Path, project: Path) -> bool:
    resolved, project = path.resolve(), project.resolve()
    roots = {project}
    marker = project / '.git'
    # A worktree must also protect the main checkout, not just its own tree.
    if marker.is_file():
        value = marker.read_text(encoding='utf-8').strip()
        if value.startswith('gitdir: '):
            gitdir = (project / value[8:]).resolve()
            common = gitdir / 'commondir'
            if common.is_file():
                shared = (gitdir / common.read_text(encoding='utf-8').strip()).resolve()
                if shared.name == '.git':
                    roots.add(shared.parent)
    return any(resolved.is_relative_to(root) for root in roots)


def load_profile(profile: Path, secrets: Path | None = None):
    from dotenv import load_dotenv
    profile = profile.resolve()
    if not profile.is_file():
        raise ValueError('Profil local absent.')
    if secrets is not None:
        load_dotenv(secrets.resolve(), override=False)
    load_dotenv(profile, override=True)
    # All relative paths are bound to the profile, never the terminal cwd.
    for name in PATH_SETTINGS:
        value = (os.getenv(name) or '').strip()
        if value:
            path = Path(value).expanduser()
            os.environ[name] = str((profile.parent / path).resolve() if not path.is_absolute() else path.resolve())


def preflight(*, available=None, version=None):
    from src.legal_retrieval.corpus.store import load_store
    from src.legal_retrieval.search import dense_local, rerank
    available = available or (lambda name: importlib.util.find_spec(name) is not None)
    version = version or installed_version
    blockers = []
    modules = {n:bool(available(n)) for n in ('paddleocr','paddle','cv2','fitz','PIL','numpy',
                                             'torch','transformers','onnxruntime')}
    for name in ('paddleocr','paddle','cv2','fitz','PIL','numpy'):
        if not modules[name]: blockers.append('MODULE_ABSENT:'+name)
    if os.getenv('DS3_HANDLER_MODE') != 'live': blockers.append('DS3_LIVE_REQUIRED')
    if not os.getenv('GEMINI_API_KEY'): blockers.append('GEMINI_KEY_ABSENT')
    if any(os.getenv(n, '0') not in {'0',''} for n in OCR_OPTIONS): blockers.append('OCR_EXPERIMENTAL_ENABLED')
    if os.getenv('DS3_OCR_INPROCESS', '0') not in {'0',''}: blockers.append('OCR_PROCESS_ISOLATION_REQUIRED')
    if any(os.getenv(n) != '1' for n in ('HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE')):
        blockers.append('DS2_OFFLINE_REQUIRED')
    paths = {n:os.getenv(n) or None for n in PATH_SETTINGS}
    for name in PATH_SETTINGS:
        if not paths[name]: blockers.append('PATH_ABSENT:'+name)
    project = Path(__file__).resolve().parents[2]
    for name in ('DS3_STORAGE_ROOT', 'DS3_CACHE_DIR'):
        if paths[name] and _inside_checkout(Path(paths[name]), project):
            blockers.append('DS3_STORAGE_INSIDE_PROJECT:'+name)
    pinned = {}
    requirements = project/'src/legal_retrieval/requirements-rerank.txt'
    for line in requirements.read_text(encoding='utf-8').splitlines():
        match = re.fullmatch(r'([a-zA-Z0-9_-]+)==([^ #]+)',line.strip())
        if match: pinned[match[1]] = match[2]
    versions = {}
    for name in ('torch','transformers','onnxruntime'):
        if modules[name]:
            try: versions[name] = version(name)
            except PackageNotFoundError: versions[name] = None
            if versions[name] != pinned.get(name): blockers.append('DS2_VERSION_MISMATCH:'+name)
    artifacts = {}
    try:
        dense = dense_local.config();rank = rerank.config()
        if dense.mode != 'on' or rank.mode != 'porte' or rank.backend != 'onnx':
            blockers.append('DS2_DEMO_POLICY_MISMATCH')
        for name in ('torch','transformers','onnxruntime'):
            if not modules[name]: blockers.append('MODULE_ABSENT:'+name)
        for name in ('DS2_DENSE_DIR','DS2_RERANK_ONNX_DIR'):
            if paths[name] and Path(paths[name]).resolve().is_relative_to(project):
                blockers.append('DS2_CACHE_INSIDE_PROJECT:'+name)
        artifacts['dense_index'] = str(dense_local.index_dir(dense.model,dense.revision))
        artifacts['reranker_onnx'] = str(rerank.onnx_model_path(rank.model,rank.revision))
        artifacts['dense_present'] = all((Path(artifacts['dense_index'])/f).is_file()
            for f in (dense_local.META_FILENAME,dense_local.VECTORS_FILENAME))
        artifacts['reranker_present'] = Path(artifacts['reranker_onnx']).is_file()
        if not artifacts['dense_present']: blockers.append('DS2_DENSE_INDEX_ABSENT')
        if not artifacts['reranker_present']: blockers.append('DS2_ONNX_ABSENT')
        hub = Path(os.getenv('HF_HUB_CACHE') or str(Path(os.getenv('HF_HOME') or '.')/'hub'))
        for label, model, revision in [('dense',dense.model,dense.revision),('reranker',rank.model,rank.revision)]:
            folder = hub/('models--'+model.replace('/','--'))/'snapshots'/revision
            artifacts[label+'_hf_snapshot'] = str(folder)
            tokenizer = any((folder/f).is_file() for f in ('tokenizer.json','vocab.txt','sentencepiece.bpe.model'))
            if not (folder/'config.json').is_file() or not tokenizer:
                blockers.append('HF_SNAPSHOT_ABSENT_OR_INCOMPLETE:'+label)
            if label == 'dense' and not any(folder.glob('*.safetensors')) and not any(folder.glob('*.bin')):
                blockers.append('HF_DENSE_WEIGHTS_ABSENT')
        store = load_store()
        artifacts['corpus_loaded'] = store is not None
        if store is not None:
            artifacts['corpus_documents'] = sum(len(group) for group in store.groups.values())
            artifacts['corpus_sources'] = len(store.sources)
        if store is None: blockers.append('DS2_CORPUS_ABSENT')
        elif artifacts['dense_present']:
            try:
                dense_local.load_index(store)
                artifacts['dense_corpus_validated'] = True
            except (dense_local.DenseIndexError, OSError, ValueError, ImportError):
                blockers.append('DS2_DENSE_INDEX_INVALID_OR_STALE')
    except (dense_local.DenseIndexError, rerank.RerankError, OSError, ValueError, KeyError):
        blockers.append('DS2_CONFIGURATION_INVALID')
    if os.getenv('DS1_DEMO_HOST','127.0.0.1') != '127.0.0.1': blockers.append('LOCALHOST_REQUIRED')
    try:
        if not 1 <= int(os.getenv('DS1_DEMO_PORT','8000')) <= 65535: blockers.append('PORT_INVALID')
    except ValueError:
        blockers.append('PORT_INVALID')
    return {'ready_for_start':not blockers,'blockers':blockers,'python':sys.executable,
        'modules_present':modules,'versions':versions,'ds2_pins':pinned,'paths':paths,'artifacts':artifacts,
        'python_version':'.'.join(map(str,sys.version_info[:3])),
        'gemini_key_present':bool(os.getenv('GEMINI_API_KEY')),
        'strict_dossier':'not_configured','scope':'local_configuration_only; no LIVE qualification',
        'checks':'presence/index checks only; model loading and inference not measured'}


def main(argv=None):
    parser = argparse.ArgumentParser(description='Contrôle et lancement local stable 9anoun')
    parser.add_argument('--profile',type=Path,required=True)
    parser.add_argument('--secrets',type=Path)
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--prepare-directories',action='store_true')
    parser.add_argument('--server-factory',help='module:function fourni par le serveur, jamais par HTTP')
    parser.add_argument('--require-strict',action='store_true')
    args = parser.parse_args(argv)
    try:
        load_profile(args.profile,args.secrets)
        if args.prepare_directories:
            for name in PATH_SETTINGS:
                if name != 'DS2_CORPUS_DIR' and os.getenv(name): Path(os.environ[name]).mkdir(parents=True,exist_ok=True)
        report = preflight()
        if args.require_strict and not args.server_factory:
            report['blockers'].append('STRICT_SERVER_FACTORY_ABSENT')
            report['ready_for_start'] = False
        if args.server_factory:
            if not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*',args.server_factory):
                raise ValueError('Fabrique serveur invalide.')
            report['strict_dossier'] = 'factory_supplied_not_evaluated'
            if args.check and args.require_strict:
                report['blockers'].append('STRICT_FACTORY_NOT_VALIDATED')
                report['ready_for_start'] = False
        if args.check:
            print(json.dumps(report,ensure_ascii=True,indent=2))
            return 0 if report['ready_for_start'] else 2
        if not report['ready_for_start']:
            print(json.dumps(report,ensure_ascii=True,indent=2))
            return 2
        from . import web_app
        if args.server_factory:
            if not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*',args.server_factory):
                raise ValueError('Fabrique serveur invalide.')
            module,name = args.server_factory.split(':')
            runtime = getattr(importlib.import_module(module),name)()
            web_app.configure_dossier_server(runtime)
        host = os.getenv('DS1_DEMO_HOST','127.0.0.1')
        if host != '127.0.0.1': raise ValueError('Lancement réservé au poste local.')
        port = int(os.getenv('DS1_DEMO_PORT','8000'))
        if not 1 <= port <= 65535: raise ValueError('Port invalide.')
        web_app.HOST,web_app.PORT = host,port
        web_app.main()
        return 0
    except Exception as error:  # noqa: BLE001 - redacted CLI boundary, never expose exception secrets
        # Do not print exception messages or environment values containing keys.
        print(json.dumps({'error':'CONFIGURATION_OR_START_FAILED','type':type(error).__name__}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
