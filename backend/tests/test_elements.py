from app.elements import ElementRule, RULES, extract_elements
from fastapi.testclient import TestClient
from app.main import app


def test_business_elements_are_extracted_with_evidence():
    items = extract_elements("华东区 2024 年销售额排名")
    values = {(item["kind"], item["canonical"], item["value"]) for item in items}
    assert ("metric", "net_sales", "net_sales") in values
    assert ("dimension", "region", "region") in values
    assert ("filter", "region=华东", "region=华东") in values
    assert ("time", "year", "2024") in values
    assert ("operation", "ranking", "ranking") in values
    assert all(item["surface"] for item in items)


def test_rules_are_declarative_and_extensible(monkeypatch):
    monkeypatch.setattr("app.elements.RULES", RULES + (
        ElementRule("metric", "profit", r"利润", "收入减去成本"),
    ))
    assert extract_elements("利润是多少？")[-1]["canonical"] == "profit"


def test_api_exposes_elements_for_explanation():
    with TestClient(app) as client:
        response = client.post("/api/ask", json={"question": "华东区 2024 年销售额是多少？"})
    assert response.status_code == 200
    elements = response.json()["explanation"]["elements"]
    assert any(item["canonical"] == "net_sales" for item in elements)
    assert any(item["value"] == "2024" for item in elements)
