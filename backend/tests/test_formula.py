from fastapi.testclient import TestClient

from app.formula import recognize
from app.main import app


def test_formula_recognizer_requires_both_named_inputs():
    assert recognize("订单金额 1000 元，退款金额 80 元，净销售额是多少？")["result"] == 920
    assert recognize("订单金额 1000 元，净销售额是多少？") is None
    assert recognize("计算 1000-80") is None


def test_formula_answer_shows_expression_and_document_source():
    with TestClient(app) as client:
        response = client.post("/api/ask", json={"question": "订单金额 1000 元，退款金额 80 元，净销售额是多少？"})
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "calculation"
    assert "920.00" in body["answer"]
    assert body["explanation"]["formula"]["expression"] == "1000.00 - 80.00"
    assert body["explanation"]["sources"][0]["document"] == "metric_definition.md"
