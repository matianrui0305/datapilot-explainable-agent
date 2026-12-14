import pytest
from fastapi.testclient import TestClient

from app.main import app


COUNTRIES = [
    ("美国", "USA", 13, 523.06),
    ("加拿大", "Canada", 8, 303.96),
    ("巴西", "Brazil", 5, 190.10),
    ("法国", "France", 5, 195.10),
    ("德国", "Germany", 4, 156.48),
    ("英国", "United Kingdom", 3, 112.86),
]


@pytest.mark.parametrize("chinese,database_value,customers,revenue", COUNTRIES)
def test_supported_country_customer_count(chinese, database_value, customers, revenue):
    with TestClient(app) as client:
        body = client.post("/api/ask", json={"question": f"{chinese}客户数量是多少？"}).json()
    assert body["mode"] == "data"
    assert body["explanation"]["intent"] == "country_customer_count"
    assert body["explanation"]["params"] == {"country": database_value}
    assert body["explanation"]["rows"][0]["value"] == customers
    assert body["explanation"]["semantic_validation"]["status"] == "passed"


@pytest.mark.parametrize("chinese,database_value,customers,revenue", COUNTRIES)
def test_supported_country_revenue(chinese, database_value, customers, revenue):
    with TestClient(app) as client:
        body = client.post("/api/ask", json={"question": f"{chinese}销售额是多少？"}).json()
    assert body["mode"] == "data"
    assert body["explanation"]["intent"] == "country_revenue"
    assert body["explanation"]["params"] == {"country": database_value}
    assert body["explanation"]["rows"][0]["value"] == pytest.approx(revenue)
    assert ":country" in body["explanation"]["sql"]
