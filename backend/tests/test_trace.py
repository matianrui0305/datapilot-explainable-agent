from fastapi.testclient import TestClient

from app.main import app


def test_data_response_has_auditable_stage_timings():
    with TestClient(app) as client:
        body = client.post("/api/ask", json={"question": "客户数量是多少？"}).json()
    trace = body["explanation"]["trace"]
    assert len(trace["trace_id"]) == 16
    assert trace["stages_ms"]["route"] >= 0
    assert trace["stages_ms"]["database"] >= 0
    assert trace["stages_ms"]["total"] >= trace["stages_ms"]["database"]


def test_hybrid_trace_separates_database_and_retrieval():
    with TestClient(app) as client:
        body = client.post("/api/ask", json={"question": "华东区 2024 年销售额是多少，同时统计口径是什么？"}).json()
    stages = body["explanation"]["trace"]["stages_ms"]
    assert set(("route", "database", "retrieval", "total")).issubset(stages)
