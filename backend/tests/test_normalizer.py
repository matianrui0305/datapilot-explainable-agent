from fastapi.testclient import TestClient

from app.normalizer import normalize
from app.main import app


def test_typo_and_synonym_normalization_is_auditable():
    normalized, corrections = normalize("华冻区 2024 年营业额是多少？")
    assert normalized == "华东区 2024 年销售额是多少？"
    assert corrections == [
        {"original": "华冻", "replacement": "华东", "reason": "区域错别字"},
        {"original": "营业额", "replacement": "销售额", "reason": "业务同义词"},
    ]


def test_corrected_question_executes_and_exposes_corrections():
    with TestClient(app) as client:
        response = client.post("/api/ask", json={"question": "华冻区 2024 年销受额是多少？"})
    assert response.status_code == 200
    body = response.json()
    assert "316000" in body["answer"]
    assert len(body["explanation"]["normalization"]) == 2
