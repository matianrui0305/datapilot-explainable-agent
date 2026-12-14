from app.table_layout import detect


def region(text, x, y):
    return {"text": text, "confidence": 0.92,
            "box": [[x, y], [x + 40, y], [x + 40, y + 10], [x, y + 10]]}


def test_cell_coordinates_and_confidence_preserve_source():
    source = [region("地区", 10, 10), region("销售额", 100, 10),
              region("华东", 10, 30), region("200", 100, 30)]
    result = detect(source)[0]
    assert result["rows"] == [["地区", "销售额"], ["华东", "200"]]
    value = result["cells"][1][1]
    assert value == {"text": "200", "row": 2, "column": 2,
                     "bbox": [100, 30, 140, 40], "confidence": 0.92, "status": "candidate"}


def test_invalid_geometry_is_not_promoted_to_evidence():
    assert detect([{"text": "错误", "box": [[float("nan"), 0]] * 4}]) == []
    assert detect([{"text": "错误", "box": [["bad", 0]] * 4}]) == []
    assert detect([{"text": "错误", "box": [[0, 0]] * 4}]) == []
