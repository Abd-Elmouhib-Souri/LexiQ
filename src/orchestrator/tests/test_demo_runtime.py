"""Préflight local : données synthétiques, aucun modèle ni service externe lancé."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.orchestrator import demo_runtime
from src.legal_retrieval.corpus import store
from src.legal_retrieval.search import dense_local, rerank


@pytest.fixture
def configured(monkeypatch,tmp_path):
    for name in demo_runtime.PATH_SETTINGS:
        path=tmp_path/name;path.mkdir()
        monkeypatch.setenv(name,str(path))
    for name,value in {'DS3_HANDLER_MODE':'live','GEMINI_API_KEY':'api-secret-test-only',
        'DS2_DENSE_LOCAL':'on','DS2_RERANK':'porte','DS2_RERANK_BACKEND':'onnx',
        'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','DS3_OCR_INPROCESS':'0',
        'DS1_DEMO_HOST':'127.0.0.1','DS1_DEMO_PORT':'8000',
        **{name:'0' for name in demo_runtime.OCR_OPTIONS}}.items():monkeypatch.setenv(name,value)
    dense=dense_local.config();rank=rerank.config()
    folder=dense_local.index_dir(dense.model,dense.revision);folder.mkdir(parents=True)
    for filename in [dense_local.META_FILENAME,dense_local.VECTORS_FILENAME]:(folder/filename).write_bytes(b'fixture')
    onnx=rerank.onnx_model_path(rank.model,rank.revision);onnx.parent.mkdir(parents=True);onnx.write_bytes(b'fixture')
    for cfg in [dense,rank]:
        path=Path(os.environ['HF_HUB_CACHE'])/('models--'+cfg.model.replace('/','--'))/'snapshots'/cfg.revision
        path.mkdir(parents=True)
        for filename in ['config.json','tokenizer.json','model.safetensors']:(path/filename).write_bytes(b'fixture')
    monkeypatch.setattr(store,'load_store',lambda:SimpleNamespace(groups={'g':[{}]},sources={'s':{}}))
    monkeypatch.setattr(dense_local,'load_index',lambda source:object())
    pins={'torch':'2.11.0+cpu','transformers':'5.10.2','onnxruntime':'1.32.0'}
    return lambda **kw:demo_runtime.preflight(available=kw.get('available',lambda name:True),version=kw.get('version',lambda name:pins[name]))


def test_presence_check_ready_without_loading_models_or_exposing_secrets(configured):
    result=configured()
    assert result['ready_for_start'] and result['artifacts']['dense_corpus_validated'], result
    assert result['strict_dossier']=='not_configured'
    assert result['gemini_key_present'] is True
    assert 'api-secret-test-only' not in json.dumps(result)


@pytest.mark.parametrize('defect,blocker',[
    ('module','MODULE_ABSENT:onnxruntime'),('version','DS2_VERSION_MISMATCH:onnxruntime'),
    ('index','DS2_DENSE_INDEX_ABSENT'),('onnx','DS2_ONNX_ABSENT'),
    ('model','HF_SNAPSHOT_ABSENT_OR_INCOMPLETE:dense'),('stale','DS2_DENSE_INDEX_INVALID_OR_STALE'),
    ('corpus','DS2_CORPUS_ABSENT'),('offline','DS2_OFFLINE_REQUIRED'),
    ('experimental','OCR_EXPERIMENTAL_ENABLED'),('host','LOCALHOST_REQUIRED'),('port','PORT_INVALID'),
    ('key','GEMINI_KEY_ABSENT')])
def test_missing_or_unqualified_configuration_is_not_ready(configured,monkeypatch,defect,blocker):
    kwargs={}
    if defect=='module':kwargs['available']=lambda name:name!='onnxruntime'
    if defect=='version':kwargs['version']=lambda name:'not-the-pinned-version'
    if defect=='index':(dense_local.index_dir()/dense_local.VECTORS_FILENAME).unlink()
    if defect=='onnx':rerank.onnx_model_path().unlink()
    if defect=='model':
        cfg=dense_local.config()
        (Path(os.environ['HF_HUB_CACHE'])/('models--'+cfg.model.replace('/','--'))/'snapshots'/cfg.revision/'config.json').unlink()
    if defect=='stale':monkeypatch.setattr(dense_local,'load_index',lambda source:(_ for _ in ()).throw(dense_local.DenseIndexError('fixture')))
    if defect=='corpus':monkeypatch.setattr(store,'load_store',lambda:None)
    if defect=='offline':monkeypatch.setenv('HF_HUB_OFFLINE','0')
    if defect=='experimental':monkeypatch.setenv('DS3_OCR_COLONNES','1')
    if defect=='host':monkeypatch.setenv('DS1_DEMO_HOST','0.0.0.0')
    if defect=='port':monkeypatch.setenv('DS1_DEMO_PORT','invalid')
    if defect=='key':monkeypatch.delenv('GEMINI_API_KEY')
    result=configured(**kwargs)
    assert not result['ready_for_start'] and blocker in result['blockers']
    assert os.environ['DS2_DENSE_LOCAL']=='on' and os.environ['DS2_RERANK']=='porte'


def test_relative_paths_are_bound_to_profile_and_profile_wins_over_shell(tmp_path,monkeypatch):
    profile=tmp_path/'demo.env';secrets=tmp_path/'secrets.env'
    profile.write_text('DS3_CACHE_DIR=cache\nDS3_OCR_CHIFFRES_FT=0\n',encoding='utf-8')
    secrets.write_text('GEMINI_API_KEY=from-file\n',encoding='utf-8')
    monkeypatch.setenv('GEMINI_API_KEY','already-present')
    monkeypatch.setenv('DS3_OCR_CHIFFRES_FT','1')
    monkeypatch.chdir(tmp_path.parent)
    for name in demo_runtime.PATH_SETTINGS:monkeypatch.delenv(name,raising=False)
    demo_runtime.load_profile(profile,secrets)
    assert os.environ['DS3_CACHE_DIR']==str(tmp_path/'cache')
    assert os.environ['DS3_OCR_CHIFFRES_FT']=='0'
    assert os.environ['GEMINI_API_KEY']=='already-present'


def test_table_ocr_inherited_from_shell_is_blocked(configured, monkeypatch):
    monkeypatch.setenv('DS3_OCR_TABLEAUX', '1')
    assert 'OCR_EXPERIMENTAL_ENABLED' in configured()['blockers']


@pytest.mark.parametrize('name', ['DS3_STORAGE_ROOT', 'DS3_CACHE_DIR'])
@pytest.mark.parametrize('location', ['current', 'main_checkout'])
def test_ds3_storage_inside_any_checkout_is_blocked(configured, monkeypatch, tmp_path, name, location):
    project = Path(demo_runtime.__file__).resolve().parents[2]
    if location == 'current':
        target = project / 'config/tmp/demo_storage'
    else:
        checkout = tmp_path / 'main-checkout'
        checkout.mkdir()
        (checkout / '.git/worktrees/fixture').mkdir(parents=True)
        (checkout / '.git/worktrees/fixture/commondir').write_text('../..', encoding='utf-8')
        worktree = tmp_path / 'fixture-worktree'
        worktree.mkdir()
        (worktree / '.git').write_text('gitdir: '+str(checkout / '.git/worktrees/fixture'), encoding='utf-8')
        assert demo_runtime._inside_checkout(checkout / 'config/tmp/demo_storage', worktree)
        target = project / 'config/tmp/demo_storage'
    monkeypatch.setenv(name, str(target))
    result = configured()
    assert not result['ready_for_start']
    assert 'DS3_STORAGE_INSIDE_PROJECT:'+name in result['blockers']


def test_profile_inside_config_does_not_allow_tracked_ds3_paths(configured, monkeypatch):
    project = Path(demo_runtime.__file__).resolve().parents[2]
    monkeypatch.setenv('DS3_CACHE_DIR', str(project / 'config/tmp/demo_ocr_cache'))
    assert 'DS3_STORAGE_INSIDE_PROJECT:DS3_CACHE_DIR' in configured()['blockers']


def test_check_does_not_execute_server_factory_or_launch_server(tmp_path,monkeypatch,capsys):
    profile=tmp_path/'demo.env';profile.write_text('',encoding='utf-8')
    monkeypatch.setattr(demo_runtime,'preflight',lambda:{'ready_for_start':True,'blockers':[]})
    monkeypatch.setattr(demo_runtime.importlib,'import_module',lambda name:pytest.fail('Check must not execute a factory'))
    code=demo_runtime.main(['--profile',str(profile),'--check','--require-strict','--server-factory','trusted.factory:build'])
    result=json.loads(capsys.readouterr().out)
    assert code==2 and 'STRICT_FACTORY_NOT_VALIDATED' in result['blockers']


def test_missing_strict_factory_does_not_claim_readiness(tmp_path,monkeypatch,capsys):
    profile=tmp_path/'demo.env';profile.write_text('',encoding='utf-8')
    monkeypatch.setattr(demo_runtime,'preflight',lambda:{'ready_for_start':True,'blockers':[]})
    assert demo_runtime.main(['--profile',str(profile),'--check','--require-strict'])==2
    assert 'STRICT_SERVER_FACTORY_ABSENT' in capsys.readouterr().out


def test_start_failure_does_not_expose_exception_secret(tmp_path,monkeypatch,capsys):
    profile=tmp_path/'demo.env';profile.write_text('',encoding='utf-8')
    monkeypatch.setattr(demo_runtime,'preflight',lambda:{'ready_for_start':True,'blockers':[]})
    def factory():raise RuntimeError('api-secret-test-only')
    original_import=demo_runtime.importlib.import_module
    monkeypatch.setattr(demo_runtime.importlib,'import_module',lambda name,package=None:
        SimpleNamespace(build=factory) if name=='trusted.factory' else original_import(name,package))
    assert demo_runtime.main(['--profile',str(profile),'--server-factory','trusted.factory:build'])==2
    text=capsys.readouterr().out
    assert 'RuntimeError' in text and 'api-secret-test-only' not in text
