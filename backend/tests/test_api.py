from fastapi.testclient import TestClient
from app.main import app
from app.sql_guard import UnsafeSqlError, validate_readonly_sql

def test_health_and_data_question():
    with TestClient(app) as client:
        assert client.get("/health").json()["status"] == "ok"
        assert client.get("/").json()["docs"] == "/docs"
        body = client.post("/api/ask", json={"question": "华东区 2024 年销售额是多少？"}).json()
        assert body["mode"] == "data"
        assert "sales_records" in body["explanation"]["data_source"]
        assert "316000" in body["answer"]

def test_document_question_has_source():
    with TestClient(app) as client:
        body = client.post("/api/ask", json={"question": "销售额的统计口径是什么？"}).json()
        assert body["mode"] == "document"
        assert body["explanation"]["sources"][0]["document"] == "metric_definition.md"
        assert "定义" in body["answer"]

def test_sql_guard_allows_only_authorized_read_queries():
    validate_readonly_sql("SELECT SUM(amount) FROM sales_records WHERE region = :region")
    for unsafe_sql in ("DELETE FROM sales_records", "SELECT * FROM users", "SELECT * FROM sales_records; DROP TABLE sales_records"):
        try:
            validate_readonly_sql(unsafe_sql)
            assert False, f"should reject: {unsafe_sql}"
        except UnsafeSqlError:
            pass

def test_document_default_scope_resolves_aggregate_and_is_disclosed():
    with TestClient(app) as client:
        body = client.post("/api/ask", json={"question": "销售额是多少？"}).json()
        assert body["mode"] == "data"
        assert body["explanation"]["semantic_contracts"]
        assert body["explanation"]["assumptions"]
        assert "未指定时间" in body["answer"]


def test_document_count_word_is_not_intercepted_by_database_clarification():
    with TestClient(app) as client:
        response = client.post("/api/ask", json={
            "question": "财务报告说明 named defendant lawsuits 涉及大约多少名 individual claimants？"
        })
    assert response.status_code == 200
    assert response.json()["mode"] == "document"
