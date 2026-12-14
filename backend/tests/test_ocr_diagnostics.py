from PIL import Image
from app import ocr
from app.document_quality import assess


def test_weak_rotated_ocr_warns_about_confidence_and_orientation():
    quality, _ = assess([{"page": 2, "text": "正文" * 40,
                          "regions": [{"confidence": 0.65, "rotation": 180}]}])
    assert quality["status"] == "warning"
    assert quality["ocr_confidence_mean"] == 0.65
    assert quality["orientation_recovered_pages"] == [2]


def test_rotation_boxes_are_mapped_back_to_original_image(monkeypatch):
    text = "倒置的原始扫描图片已经成功恢复出完整正文" * 3
    calls = iter([
        ("", []), ("", []), ("", []),
        (text, [{"confidence": 0.99, "text": text, "box": [[5, 4], [15, 4], [15, 10], [5, 10]]}]),
        ("", []),
    ])
    monkeypatch.setattr(ocr, "_recognize_array", lambda array: next(calls))
    _, regions = ocr._recognize_with_recovery(Image.new("RGB", (40, 20)))
    assert regions[0]["rotation"] == 180
    assert regions[0]["box"][0] == [35, 16]
    assert regions[0]["coordinate_frame"] == "original_image"
