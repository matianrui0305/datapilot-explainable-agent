import base64
import pytest
from fastapi.testclient import TestClient
from app import ingest, rag
from app.main import app


def test_original_download_and_page_evidence_are_hash_bound(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, 'UPLOAD_DIR', tmp_path)
    monkeypatch.setattr(rag, 'UPLOAD_DIR', tmp_path)
    content = '# 原文验收\n文字来源必须可核对。'.encode()
    with TestClient(app) as client:
        imported = client.post('/api/documents/import', json={'filename':'证据.md','content_base64':base64.b64encode(content).decode()})
        assert imported.status_code == 200
        doc = imported.json()
        page = client.get(f"/api/documents/{doc['id']}/pages/1").json()
        assert page['sha256'] == doc['sha256'] and '必须可核对' in page['text']
        original = client.get(f"/api/documents/{doc['id']}/original")
        assert original.content == content
        assert original.headers['content-disposition'].startswith('attachment;')
        assert original.headers['x-content-type-options'] == 'nosniff'
        assert client.get(f"/api/documents/{doc['id']}/pages/2").status_code == 404
        (tmp_path / f"{doc['id']}.source").write_bytes(b'changed')
        assert client.get(f"/api/documents/{doc['id']}/original").status_code == 404


def test_legacy_uploads_and_traversal_are_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, 'UPLOAD_DIR', tmp_path)
    doc = ingest.extract('old.txt', b'legacy text')
    ingest.persist(doc)
    with pytest.raises(ingest.DocumentImportError, match='历史上传'):
        ingest.original_content(doc['id'])
    with pytest.raises(ingest.DocumentImportError, match='编号'):
        ingest.read_document('../secret')


def test_mismatching_original_is_not_persisted(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, 'UPLOAD_DIR', tmp_path)
    doc = ingest.extract('test.txt', b'correct')
    with pytest.raises(ingest.DocumentImportError, match='哈希'):
        ingest.persist(doc, b'wrong')
    assert not list(tmp_path.iterdir())
