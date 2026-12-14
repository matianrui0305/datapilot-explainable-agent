import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import ingest
from app.ingest import DocumentImportError, extract
from app.main import app


def test_text_document_can_be_imported_and_queried(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr("app.rag.UPLOAD_DIR", tmp_path)
    content = "项目验收规则：蓝色方案需要先完成数据核验，再生成验收报告。".encode()
    with TestClient(app) as client:
        imported = client.post(
            "/api/documents/import",
            json={"filename": "验收规则.txt", "content_base64": base64.b64encode(content).decode()},
        )
        assert imported.status_code == 200
        assert imported.json()["status"] == "indexed"
        assert "outline" in imported.json()
        result = client.post("/api/ask", json={"question": "上传文档中蓝色方案的验收规则是什么？"}).json()
    assert result["explanation"]["sources"][0]["dataset"] == "用户导入知识库"
    assert "数据核验" in result["answer"]


def test_unsupported_document_type_is_rejected():
    try:
        extract("payload.exe", b"not executable")
        assert False
    except DocumentImportError as exc:
        assert "仅支持" in str(exc)


def test_image_is_ocr_indexed_with_regions(monkeypatch):
    monkeypatch.setattr(ingest, "ocr_image", lambda content: ("扫描图片中的验收规则", [{"text": "扫描图片中的验收规则", "confidence": 0.98, "box": [[0, 0], [1, 0], [1, 1], [0, 1]]}]))
    document = extract("scan.png", b"fake-image")
    assert document["extraction"] == {"method": "ocr", "ocr_pages": 1, "regions": 1, "table_candidates": 0, "chart_candidates": 0}
    assert document["pages"][0]["ocr"] is True


def test_upside_down_image_uses_rotation_recovery(monkeypatch):
    from PIL import Image
    from app import ocr

    calls = iter([
        ("x", [{"text": "x", "confidence": 0.2, "box": [[0, 0]] * 4}]),
        ("x", [{"text": "x", "confidence": 0.2, "box": [[0, 0]] * 4}]),
        ("少量", [{"text": "少量", "confidence": 0.3, "box": [[0, 0]] * 4}]),
        ("倒置扫描件已经恢复出完整文字内容", [{"text": "倒置扫描件已经恢复出完整文字内容", "confidence": 0.99, "box": [[0, 0]] * 4}]),
        ("少量", [{"text": "少量", "confidence": 0.3, "box": [[0, 0]] * 4}]),
    ])
    monkeypatch.setattr(ocr, "_recognize_array", lambda array: next(calls))
    text, regions = ocr._recognize_with_recovery(Image.new("RGB", (40, 20), "white"))
    assert "完整文字" in text
    assert regions[0]["rotation"] == 180


def test_clear_image_avoids_redundant_ocr_passes(monkeypatch):
    from PIL import Image
    from app import ocr

    calls = []

    def recognize(array):
        calls.append(array)
        text = "清晰扫描页已经识别出足够长的正文内容，可直接采用而不需要重复识别。" * 2
        return text, [{"text": text, "confidence": 0.99, "box": [[0, 0]] * 4}]

    monkeypatch.setattr(ocr, "_recognize_array", recognize)
    text, regions = ocr._recognize_with_recovery(Image.new("RGB", (40, 20), "white"))
    assert "清晰扫描页" in text
    assert regions[0]["rotation"] == 0
    assert len(calls) == 1


def test_competition_pdf_text_is_extractable():
    topic_dir = Path(__file__).resolve().parents[2] / "work" / "race_topics"
    matches = sorted(topic_dir.glob("8 *.pdf")) if topic_dir.is_dir() else []
    if not matches:
        pytest.skip("赛题 PDF 属于组委会材料，不随源码包分发；仅在开发机存在时执行")
    topic_pdf = matches[0]
    document = extract(topic_pdf.name, topic_pdf.read_bytes())
    assert document["format"] == "pdf"
    assert len(document["pages"]) == 14
    assert any("问数" in page["text"] for page in document["pages"])
    assert document["quality"]["status"] in {"good", "warning"}
    assert document["complexity"]["score"] >= 2
