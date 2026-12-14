from fastapi.testclient import TestClient

from app.main import app


def test_pending_term_requires_admin_review(monkeypatch, tmp_path):
    monkeypatch.setenv("DATAPILOT_ADMIN_TOKEN", "admin-test-token")
    from app.terminology import terminology
    monkeypatch.setattr(terminology, "_path", tmp_path / "terminology.json")
    with TestClient(app) as client:
        item = client.post("/api/terminology/suggestions", json={
            "term": "出货", "candidates": ["发货金额", "发货数量"], "context": "查出货最好的区域"
        }).json()
        assert item["status"] == "pending"
        assert client.post(f"/api/terminology/{item['id']}/review", json={
            "decision": "approved", "target": "shipping_amount", "reviewer": "业务管理员"
        }).status_code == 403
        reviewed = client.post(f"/api/terminology/{item['id']}/review", headers={"X-Admin-Token": "admin-test-token"}, json={
            "decision": "approved", "target": "shipping_amount", "reviewer": "业务管理员"
        })
        assert reviewed.status_code == 200
        assert reviewed.json()["target"] == "shipping_amount"


def test_approved_term_requires_target(monkeypatch, tmp_path):
    monkeypatch.setenv("DATAPILOT_ADMIN_TOKEN", "admin-test-token")
    from app.terminology import terminology
    monkeypatch.setattr(terminology, "_path", tmp_path / "terminology.json")
    with TestClient(app) as client:
        item = client.post("/api/terminology/suggestions", json={
            "term": "客群", "candidates": ["Customer"], "context": "统计客群数量"
        }).json()
        response = client.post(f"/api/terminology/{item['id']}/review", headers={"X-Admin-Token": "admin-test-token"}, json={
            "decision": "approved", "target": "", "reviewer": "admin"
        })
    assert response.status_code == 422
