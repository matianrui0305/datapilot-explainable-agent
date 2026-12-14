from pathlib import Path
import pytest

pytestmark = pytest.mark.skipif(not (Path(__file__).resolve().parents[1] / "data/ohr_bench/sample.json").exists(), reason="Optional OHR-Bench sample is not distributed; download it for research evaluation")

from fastapi.testclient import TestClient

from app.main import app


def test_ohr_sample_metadata_is_auditable():
    with TestClient(app) as client:
        data = client.get("/api/document-dataset").json()
    assert data["source"] == "opendatalab/OHR-Bench"
    assert data["license"] == "CC-BY-4.0"
    assert data["sample_rows"] == 8
    assert "finance" in data["domains"]


def test_ohr_document_result_has_page_and_revision():
    with TestClient(app) as client:
        body = client.post(
            "/api/ask",
            json={"question": "论文说明 retrieval-augmented generation 和 self-memory 有什么关系？"},
        ).json()
    assert body["mode"] == "document"
    assert "检索原文" in body["answer"]
    assert "证据路由 → 文档检索 → 原文片段展示" == body["explanation"]["route"]
    source = body["explanation"]["sources"][0]
    assert source["dataset"] == "opendatalab/OHR-Bench"
    assert source["domain"] == "academic"
    assert source["page"] == 1
    assert len(source["revision"]) == 40
    assert "Peking University" not in source["snippet"]
    assert source['snippet'] in body['answer']
