from app.chart_layout import detect


def region(text, left, top, confidence=0.95):
    return {"text": text, "confidence": confidence, "box": [[left, top], [left + 45, top], [left + 45, top + 15], [left, top + 15]]}


def test_chart_labels_are_extracted_as_candidates():
    items = [
        region("季度销售趋势", 120, 5), region("产品A", 260, 35), region("产品B", 260, 55),
        region("100", 10, 40), region("50", 10, 90), region("0", 10, 140),
        region("一季度", 60, 160), region("二季度", 150, 160), region("三季度", 240, 160),
        region("88", 70, 70), region("96", 160, 55), region("120", 245, 35),
    ]
    chart = detect(items)[0]
    assert chart["title"] == "季度销售趋势"
    assert "一季度" in chart["x_axis_labels"]
    assert "产品A" in chart["legend_candidates"]
    assert chart["status"] == "candidate"


def test_text_without_numeric_marks_is_not_a_chart():
    assert detect([region("标题", 10, 10), region("正文", 10, 40), region("说明", 10, 70)]) == []
