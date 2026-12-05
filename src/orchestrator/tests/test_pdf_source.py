import pytest
from src.orchestrator import web_app


def test_source_pdf_resolves_only_inside_corpus(tmp_path, monkeypatch):
    monkeypatch.setattr(web_app, '_PDF_SOURCE_ROOT', tmp_path)
    source = tmp_path / 'source arabe العربية.pdf'
    source.write_bytes(b'%PDF-1.4\n')
    assert web_app.cited_pdf_path('data/raw/pdf/source arabe العربية.pdf') == source


@pytest.mark.parametrize('source',[
    '../secret.pdf','C:/secret.pdf','data/raw/pdf/../../secret.pdf',
    'data/raw/pdf/../secret.pdf','data/raw/pdf/secret.txt',
    'data/raw/pdf/missing.pdf','data/raw/pdf/','data/raw/pdf/./a.pdf',
    'data/raw/pdf/..\\secret.pdf','https://example.com/a.pdf',
])
def test_arbitrary_paths_are_not_public_pdf_sources(tmp_path, monkeypatch, source):
    monkeypatch.setattr(web_app, '_PDF_SOURCE_ROOT', tmp_path)
    (tmp_path/'secret.txt').write_text('private')
    with pytest.raises(ValueError):
        web_app.cited_pdf_path(source)
