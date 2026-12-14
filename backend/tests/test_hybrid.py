from fastapi.testclient import TestClient

from app.agent import route
from app.main import app


def test_router_only_selects_hybrid_when_data_scope_is_explicit():
    assert route("销售额的统计口径是什么？") == "document"
    assert route("华东区 2024 年销售额是多少，同时统计口径是什么？") == "hybrid"
    assert route("加拿大客户最喜欢哪种音乐，并说明判断依据？") == "hybrid"


def test_hybrid_answer_combines_sql_rows_and_document_evidence():
    with TestClient(app) as client:
        response = client.post("/api/ask", json={"question": "华东区 2024 年销售额是多少，同时统计口径是什么？"})
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "hybrid"
    assert "316000" in body["answer"]
    assert "口径依据" in body["answer"]
    assert body["explanation"]["intent"] == "net_sales"
    assert body["explanation"]["sources"][0]["document"] == "metric_definition.md"
    assert body["explanation"]["rows"][0]["value"] == 316000


def test_open_hybrid_combines_multitable_data_and_documents(monkeypatch):
    monkeypatch.setattr("app.main.model_settings", lambda: {"ready": True})
    monkeypatch.setattr("app.main.generate_open_plan", lambda question: ({
        "action": "query", "intent": "country_genre", "sql": "SELECT 'Rock' AS genre, 107 AS quantity",
        "params": {}, "used_tables": ["Customer", "Invoice", "InvoiceLine", "Track", "Genre"],
        "used_fields": ["Customer.Country", "Genre.Name", "InvoiceLine.Quantity"], "answer_prefix": "结果",
    }, {"method": "test", "scope": "expanded", "candidates": []}))
    monkeypatch.setattr("app.main.execute_open_plan", lambda session, plan: ([{"genre": "Rock", "quantity": 107}], {"status": "passed", "attempts": 1}))
    monkeypatch.setattr("app.main.search", lambda question: [{"document": "metric.md", "snippet": "按购买数量判断。", "rank": 1}])
    monkeypatch.setattr("app.main.generate_grounded_answer", lambda *args, **kwargs: {"answer": "加拿大客户最喜欢 Rock，依据是购买数量 107。", "provider": "test"})
    with TestClient(app) as client:
        response = client.post("/api/ask", json={"question": "加拿大客户最喜欢哪种音乐类型，按购买数量判断，并说明判断依据？"})
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "hybrid"
    assert body["explanation"]["rows"][0]["genre"] == "Rock"
    assert "开放式 Schema Linking" in body["explanation"]["route"]


def test_ambiguous_preference_is_forced_to_clarify_before_model(monkeypatch):
    monkeypatch.setattr('app.main.model_settings', lambda: {'ready': True})
    monkeypatch.setattr('app.main.generate_open_plan', lambda question: (_ for _ in ()).throw(AssertionError('model must not bypass risk gate')))
    with TestClient(app) as client:
        body = client.post('/api/ask', json={'question': '加拿大客户最喜欢哪种音乐？'}).json()
    assert body['mode'] == 'clarification'
    assert body['explanation']['pending_task']['slot'] == 'preference_metric'
    assert len(body['explanation']['pending_task']['options']) == 3


def test_evidence_follow_up_reuses_previous_data_result():
    with TestClient(app) as client:
        first = client.post("/api/ask", json={"question": "华东区 2024 年销售额是多少？"}).json()
        second = client.post("/api/ask", json={"question": "这个结果的依据是什么？", "conversation_id": first["conversation_id"]})
    assert second.status_code == 200
    body = second.json()
    assert body["mode"] == "hybrid"
    assert body["explanation"]["rows"][0]["value"] == 316000
    assert "多轮指代消解" in body["explanation"]["route"]
    assert body["explanation"]["context"]["reference"] == "上一轮结果"
