from fastapi.testclient import TestClient

from app.main import app


def test_capability_manifest_separates_stable_and_missing_features():
    with TestClient(app) as client:
        response = client.get("/api/capabilities")
    assert response.status_code == 200
    body = response.json()
    assert body["version"] == "DataPilot V1.0"
    assert any("跨源" in item for item in body["stable"])
    assert any("完整准确率评测" in item for item in body["not_implemented"])
    assert not set(body["stable"]) & set(body["not_implemented"])
