from app.table_layout import detect


def cell(text, left, top, confidence=0.95):
    return {"text": text, "confidence": confidence, "box": [[left, top], [left + 60, top], [left + 60, top + 20], [left, top + 20]]}


def test_aligned_ocr_cells_become_table_candidate():
    regions = [
        cell("地区", 10, 10), cell("销售额", 100, 10), cell("退款", 200, 10),
        cell("华东", 10, 40), cell("120", 100, 40), cell("5", 200, 40),
        cell("华南", 10, 70), cell("90", 100, 70), cell("3", 200, 70),
    ]
    tables = detect(regions)
    assert tables[0]["row_count"] == 3
    assert tables[0]["column_count"] == 3
    assert tables[0]["rows"][1] == ["华东", "120", "5"]
    assert tables[0]["status"] == "candidate"


def test_paragraph_lines_are_not_reported_as_table():
    regions = [cell("第一段文字", 10, 10), cell("第二段文字", 10, 40), cell("第三段文字", 10, 70)]
    assert detect(regions) == []
