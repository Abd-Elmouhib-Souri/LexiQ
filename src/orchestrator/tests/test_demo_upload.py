from io import BytesIO
from pathlib import Path
import pytest
from PIL import Image
from src.orchestrator import demo_upload
from src.orchestrator.models import UserIdentity


@pytest.fixture
def upload(tmp_path, monkeypatch):
    monkeypatch.setattr(demo_upload, '_documents', {})
    image = BytesIO()
    Image.new('RGB', (32, 32), 'white').save(image, format='PNG')
    return dict(body=image.getvalue(), mime_type='image/png', card_id='company-demo-001',
                cards=[{'card_id':'company-demo-001','organization_id':'org-demo','card_type':'company'}],
                actor=UserIdentity('org-demo','u','comptable',frozenset({'company-demo-001'})),
                storage_root=tmp_path)


def test_upload_generates_server_reference_and_preserves_bytes(upload):
    document = demo_upload.store_upload(**upload)
    path = Path(upload['storage_root']) / 'cards/company-demo-001/documents' / document['document_id'] / document['file_name']
    assert path.read_bytes() == upload['body']
    assert document['storage_ref'].endswith(document['document_id'])
    listed = demo_upload.uploaded_documents(upload['card_id'])
    listed[0]['file_name'] = 'changed'
    assert demo_upload.uploaded_documents(upload['card_id'])[0] == document


@pytest.mark.parametrize('change', [
    {'body':b''}, {'body':b'not an image'}, {'mime_type':'image/jpeg'},
    {'card_id':'../other'}, {'storage_root':None}, {'mime_type':'text/html'},
    {'actor':UserIdentity('other','u','comptable',frozenset({'company-demo-001'}))},
])
def test_invalid_upload_never_registers_document(upload, change):
    with pytest.raises(ValueError):
        demo_upload.store_upload(**(upload | change))
    assert demo_upload.uploaded_documents('company-demo-001') == []


def test_upload_capacity_does_not_create_extra_file(upload, monkeypatch):
    monkeypatch.setattr(demo_upload, '_documents', {'x':[{}] * 20})
    with pytest.raises(ValueError, match='20 documents'):
        demo_upload.store_upload(**upload)
    assert not list(Path(upload['storage_root']).rglob('*.png'))


def test_same_image_is_not_registered_or_queued_as_a_new_document(upload):
    first = demo_upload.store_upload(**upload)
    second = demo_upload.store_upload(**upload)
    assert second == first
    assert len(demo_upload.uploaded_documents(upload['card_id'])) == 1
    assert len(list(Path(upload['storage_root']).rglob('*.png'))) == 1
