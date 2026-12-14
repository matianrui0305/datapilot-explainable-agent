import json
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app


ROOT = Path(__file__).resolve().parent.parent / "evaluation"


def test_competition_baseline_has_ten_cases_per_path():
    sql = json.loads((ROOT / "nl2sql_cases.json").read_text(encoding="utf-8"))
    rag = json.loads((ROOT / "rag_cases.json").read_text(encoding="utf-8"))
    assert len(sql) >= 10
    assert len(rag) >= 10
    assert len({case["id"] for case in sql + rag}) == len(sql) + len(rag)


def test_latest_evaluation_summary_is_available():
    with TestClient(app) as client:
        response = client.get("/api/evaluation")
    assert response.status_code == 200
    data = response.json()
    report_path = Path(__file__).resolve().parents[2] / "outputs/evaluation.json"
    if not report_path.exists():
        assert data["status"] == "not_run"
        assert "evaluate.py" in data["hint"]
        return
    assert data["status"] == "ready"
    assert data["nl2sql"]["total"] >= 10
    assert data["rag"]["total"] >= 10
