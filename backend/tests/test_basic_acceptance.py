"""Basic task acceptance: real single-table SQL and scoped, traceable RAG."""
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import main, rag
from app.chinook import ChinookSession, init_chinook
from app.nl2sql import plan, execute
from evaluate import evaluate_rag

CASES = json.loads((Path(__file__).parents[1] / 'evaluation/single_table_cases.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('case', CASES, ids=lambda case: case['id'])
def test_ten_real_single_table_queries(case):
    import re
    init_chinook()
    query = plan(case['question'])
    assert re.findall(r'\b(?:FROM|JOIN)\s+["`\[]?(\w+)', query.sql, re.I) == [case['table']]
    with ChinookSession() as session:
        answer, rows = execute(session, query)
    assert len(rows) == 1
    assert rows[0][case['row_key']] == pytest.approx(case['expected'])
    assert query.intent == case['intent']


@pytest.fixture
def isolated_documents(monkeypatch):
    candidates = [
        {'dataset': 'test', 'document': 'A.txt', 'chunk': 1, 'content': '客户数量为17。客户数量按有效客户编号去重统计。'},
        {'dataset': 'test', 'document': 'B.txt', 'chunk': 1, 'content': '客户数量为999。客户数量客户数量客户数量。'},
    ]
    monkeypatch.setattr(rag, '_candidates', lambda: [dict(item) for item in candidates])
    monkeypatch.setattr(rag, 'dense_similarities', lambda *args: None)
    return candidates


def test_selected_document_overrides_database_routing(isolated_documents):
    selected = next(item['id'] for item in rag.knowledge_documents() if item['document'] == 'A.txt')
    body = main.ask(main.AskRequest(question='客户数量是多少？', source_id=selected))
    assert body['mode'] == 'document'
    assert '17' in body['answer'] and '999' not in body['answer']
    assert body['explanation']['document_scope']['single_document'] is True
    source = body['explanation']['sources'][0]
    assert source['source_id'] == selected and source['citation_id'] == 'DOC1'
    evidence = main.retrieval_evidence(source['evidence_id'])
    assert source['snippet'].strip('…') in evidence['text']
    assert '非原文件版面' in evidence['text_scope']


def test_content_update_invalidates_old_document_and_quote(isolated_documents):
    source = rag.search('客户数量', source_id=rag.knowledge_documents()[0]['id'])[0]
    isolated_documents[0]['content'] = '客户数量更新为20。'
    with pytest.raises(ValueError, match='已更新'):
        rag.search('客户数量', source_id=source['source_id'])
    with pytest.raises(HTTPException) as error:
        main.retrieval_evidence(source['evidence_id'])
    assert error.value.status_code == 404


def test_scoped_no_hit_never_queries_other_document(isolated_documents):
    selected = rag.knowledge_documents()[0]['id']
    with pytest.raises(HTTPException) as error:
        main.ask(main.AskRequest(question='quasarxyz', source_id=selected))
    assert error.value.status_code == 404


def test_same_filename_in_distinct_datasets_has_distinct_ids(isolated_documents):
    isolated_documents[1]['document'] = 'A.txt'
    isolated_documents[1]['dataset'] = 'other'
    documents = rag.knowledge_documents()
    assert len(documents) == 2 and documents[0]['id'] != documents[1]['id']


def test_scoped_http_catalog_quote_validation_and_cors(isolated_documents):
    with TestClient(main.app) as client:
        documents = client.get('/api/knowledge-documents').json()['documents']
        selected = next(item['id'] for item in documents if item['document'] == 'A.txt')
        response = client.post('/api/ask', json={'question': '客户数量是多少？', 'source_id': selected}, headers={'Origin': 'http://localhost:5173'})
        assert response.status_code == 200
        assert response.headers['access-control-allow-origin'] == 'http://localhost:5173'
        source = response.json()['explanation']['sources'][0]
        assert client.get('/api/evidence/' + source['evidence_id']).status_code == 200
        assert client.post('/api/ask', json={'question': '客户数量', 'source_id': '../A.txt'}).status_code == 422
        assert client.post('/api/ask', json={'question': '客户数量', 'source_id': 'f' * 24}).status_code == 404
        assert client.get('/api/evidence/not-a-path').status_code == 404


def test_wrong_answer_cannot_pass_using_keyword_in_source():
    class Client:
        def post(self, *args, **kwargs):
            from direct_client import Response
            return Response(200, {'answer': '错误的无关回答', 'explanation': {'sources': [{'document': 'A', 'snippet': '正确关键词'}]}})
    result = evaluate_rag(Client(), {'question': '问题', 'document': 'A', 'answer_contains': '正确关键词'})
    assert result['passed'] is False
    assert result['answer_keyword_hit'] is False


def test_rag_evaluation_accepts_a_faithful_bilingual_keyword():
    class Client:
        def post(self, *args, **kwargs):
            from direct_client import Response
            return Response(200, {'answer': '双方放弃由陪审团审判的权利。',
                                  'explanation': {'sources': [{'document': 'A'}]}})
    result = evaluate_rag(Client(), {'question': 'jury trial?', 'document': 'A',
                                     'answer_contains': 'jury',
                                     'answer_contains_any': ['jury', '陪审团']})
    assert result['passed'] is True


def test_scoped_model_receives_only_selected_evidence(isolated_documents, monkeypatch):
    selected = rag.knowledge_documents()[0]['id']
    monkeypatch.setattr(main, 'model_settings', lambda: {'ready': True})
    def generate(question, sources):
        assert all(item['source_id'] == selected for item in sources)
        return {'answer': '有效客户为17名。', 'provider': 'DeepSeek', 'citations': ['DOC1'], 'insufficient': False}
    monkeypatch.setattr(main, 'generate_grounded_answer', generate)
    result = main.ask(main.AskRequest(question='客户数量是多少？', source_id=selected))
    assert result['answer'] == '有效客户为17名。'
    assert result['explanation']['generation']['citations'] == ['DOC1']


def test_scoped_model_failure_has_explicit_offline_fallback(isolated_documents, monkeypatch):
    from app.deepseek_client import DeepSeekError
    selected = rag.knowledge_documents()[0]['id']
    monkeypatch.setattr(main, 'model_settings', lambda: {'ready': True})
    def fail(*args):
        raise DeepSeekError('模拟超时')
    monkeypatch.setattr(main, 'generate_grounded_answer', fail)
    result = main.ask(main.AskRequest(question='客户数量是多少？', source_id=selected))
    assert result['explanation']['generation']['fallback'] is True
    assert result['answer'].startswith('检索原文（未生成综合回答）')
