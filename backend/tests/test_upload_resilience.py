from app import ingest, rag, document_formula


def test_atomic_persist_and_damaged_index_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, 'UPLOAD_DIR', tmp_path)
    monkeypatch.setattr(rag, 'UPLOAD_DIR', tmp_path)
    doc = ingest.extract('规则.md', '# 验收\n演示合计 = 参数甲 + 参数乙\n蓝色方案必须核验数据。'.encode())
    path = ingest.persist(doc)
    assert ingest.load_persisted(path)['sha256'] == doc['sha256']
    assert not list(tmp_path.glob('*.tmp'))
    damaged = tmp_path / 'broken.json'
    damaged.write_text('{broken', encoding='utf-8')
    items = ingest.list_documents()
    assert any(item.get('status') == 'damaged_index' for item in items)
    assert damaged.exists()
    assert any(f['document'] == '规则.md' for f in document_formula.catalog())
    assert any(s['document'] == '规则.md' for s in rag.search('蓝色方案核验数据'))
