"""Téléversement borné pour la démonstration locale, sans chemin client."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from threading import Lock
from uuid import uuid4
from hashlib import sha256

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_documents = {}
_digests = {}
_lock = Lock()


def uploaded_documents(card_id):
    with _lock:
        return deepcopy(_documents.get(card_id, []))


def store_upload(*, body, mime_type, card_id, cards, actor, storage_root):
    card = next((c for c in cards if c['card_id'] == card_id), None)
    if (card is None or card_id not in actor.authorized_card_ids
            or card['organization_id'] != actor.organization_id or card['card_type'] != 'company'):
        raise ValueError('Choisissez une carte société autorisée pour tester votre fiche.')
    if not body or len(body) > MAX_UPLOAD_BYTES:
        raise ValueError('Fichier vide ou trop volumineux : limite 10 Mo.')
    if not storage_root:
        raise ValueError('Le stockage DS3 doit être configuré côté serveur.')
    extensions = {'application/pdf': '.pdf', 'image/png': '.png', 'image/jpeg': '.jpg'}
    if mime_type not in extensions:
        raise ValueError('Formats acceptés : PDF, PNG et JPEG.')
    digest_key = (str(Path(storage_root).resolve()), actor.organization_id, card_id, mime_type, sha256(body).hexdigest())
    with _lock:
        existing = _digests.get(digest_key)
        if existing and any(d['document_id'] == existing['document_id'] for d in _documents.get(card_id, [])):
            return deepcopy(existing)
    try:
        if mime_type == 'application/pdf':
            import fitz
            with fitz.open(stream=body, filetype='pdf') as pdf:
                if pdf.needs_pass or not 1 <= len(pdf) <= 20:
                    raise ValueError('PDF protégé ou nombre de pages non pris en charge.')
        else:
            from PIL import Image
            with Image.open(BytesIO(body)) as image:
                expected = 'PNG' if mime_type == 'image/png' else 'JPEG'
                if image.format != expected or image.width * image.height > 25_000_000:
                    raise ValueError('Image trop grande ou format incohérent.')
                image.verify()
    except Exception:
        raise ValueError('Fichier illisible, protégé ou format incohérent.') from None
    identifier = 'upload-' + uuid4().hex
    root = Path(storage_root).resolve()
    folder = (root / 'cards' / card_id / 'documents' / identifier).resolve()
    if not folder.is_relative_to(root):
        raise ValueError('Stockage non autorisé.')
    filename = identifier + extensions[mime_type]
    document = {'document_id': identifier, 'file_name': filename, 'mime_type': mime_type,
                'storage_ref': f'tradrly://cards/{card_id}/documents/{identifier}',
                'label': 'Votre fiche téléversée · ' + identifier[-8:]}
    with _lock:
        existing = _digests.get(digest_key)
        if existing and any(d['document_id'] == existing['document_id'] for d in _documents.get(card_id, [])):
            return deepcopy(existing)
        if sum(map(len, _documents.values())) >= 20:
            raise ValueError('Limite locale atteinte : 20 documents par session serveur.')
        folder.mkdir(parents=True, exist_ok=False)
        (folder / filename).write_bytes(body)
        _documents.setdefault(card_id, []).append(document)
        _digests[digest_key] = document
    return deepcopy(document)
