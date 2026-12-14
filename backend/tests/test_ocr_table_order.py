"""Row ordering for OCR text and evidence-view labelling.

Regression guard for scanned tables where a cell's y coordinate differs by a
few pixels from the rest of its row, so a global y-sort shreds the row and the
flat OCR text ends up contradicting the reconstructed table structure.
"""
from app import ocr
from app.rag import _page_evidence_text
from app.table_layout import detect


def box(left: float, top: float, width: float = 120, height: float = 28):
    return [[left, top], [left + width, top], [left + width, top + height], [left, top + height]]


def region(text: str, left: float, top: float, width: float = 120, height: float = 28):
    return {"text": text, "confidence": 0.95, "box": box(left, top, width, height)}


def handbook_regions():
    """DP-G500 handbook table as reported in the scanned-PDF issue."""
    return [
        region("产品名称", 60, 286), region("产品编码", 220, 288),
        region("适用场景", 380, 284), region("标准保修期", 560, 287),
        region("DP-G200", 60, 326), region("工业数据网关", 220, 322),
        region("多协议设备数据汇聚", 380, 325), region("36个月", 560, 327),
        region("DP-G500", 60, 366), region("工业数据网关（5G）", 220, 362),
        region("远程站点数据回传", 380, 365), region("36个月", 560, 367),
        region("DP-E300", 60, 406), region("边缘计算盒", 220, 402),
        region("现场分析与异常检测", 380, 405), region("24个月", 560, 407),
        region("DP-S100", 60, 446), region("智能温度传感器", 220, 442),
        region("环境温度监测", 380, 445), region("24个月", 560, 447),
    ]


def test_ocr_text_keeps_each_table_row_together():
    ordered = [item["text"] for item in ocr._order_regions(handbook_regions())]
    assert ordered == [
        "产品名称", "产品编码", "适用场景", "标准保修期",
        "DP-G200", "工业数据网关", "多协议设备数据汇聚", "36个月",
        "DP-G500", "工业数据网关（5G）", "远程站点数据回传", "36个月",
        "DP-E300", "边缘计算盒", "现场分析与异常检测", "24个月",
        "DP-S100", "智能温度传感器", "环境温度监测", "24个月",
    ]


def test_offset_y_no_longer_attaches_warranty_to_wrong_model():
    ordered = [item["text"] for item in ocr._order_regions(handbook_regions())]
    dp500 = ordered.index("DP-G500")
    assert ordered[dp500:dp500 + 4] == ["DP-G500", "工业数据网关（5G）", "远程站点数据回传", "36个月"]
    dp500_index = ordered.index("DP-G500")
    # 24个月 must never be on the DP-G500 row.
    assert "24个月" not in ordered[dp500_index:dp500_index + 4]


def test_row_order_is_stable_under_input_shuffle():
    regions = handbook_regions()
    expected = [item["text"] for item in ocr._order_regions(regions)]
    assert [item["text"] for item in ocr._order_regions(list(reversed(regions)))] == expected
    assert [item["text"] for item in ocr._order_regions(regions[::2] + regions[1::2])] == expected


def test_prose_lines_are_not_merged():
    regions = [region(f"第{index}行正文", 60, 100 + index * 40, width=400) for index in range(8)]
    ordered = [item["text"] for item in ocr._order_regions(regions)]
    assert ordered == [f"第{index}行正文" for index in range(8)]


def test_missing_geometry_falls_back_to_original_order():
    regions = [{"text": "第一块"}, {"text": "第二块"}]
    assert [item["text"] for item in ocr._order_regions(regions)] == ["第一块", "第二块"]


def test_recognize_array_emits_rows_in_reading_order(monkeypatch):
    class FakeEngine:
        def __call__(self, array, use_cls=False):
            items = [
                (item["box"], item["text"], item["confidence"],)
                for item in reversed(handbook_regions())
            ]
            return items, None

    monkeypatch.setattr(ocr, "_engine", lambda: FakeEngine())
    text, _ = ocr._recognize_array(None)
    lines = text.splitlines()
    assert lines[4:8] == ["DP-G200", "工业数据网关", "多协议设备数据汇聚", "36个月"]
    assert lines[8:12] == ["DP-G500", "工业数据网关（5G）", "远程站点数据回传", "36个月"]


def test_recovered_table_structure_matches_ordered_ocr_rows():
    tables = detect(handbook_regions())
    assert tables
    rows = tables[0]["rows"]
    assert rows[1] == ["DP-G200", "工业数据网关", "多协议设备数据汇聚", "36个月"]
    assert rows[2] == ["DP-G500", "工业数据网关（5G）", "远程站点数据回传", "36个月"]
    assert rows[3] == ["DP-E300", "边缘计算盒", "现场分析与异常检测", "24个月"]


def test_page_evidence_labels_structure_as_authoritative():
    content = _page_evidence_text("DP-G500 24个月 远程站点数据回传", "DP-G500 | 远程站点数据回传 | 36个月", "")
    assert "【表格结构" in content
    assert "以此为准" in content
    assert "【OCR 原始文本" in content
    assert content.index("【表格结构") < content.index("【OCR 原始文本")


def test_page_without_table_keeps_raw_text_unchanged():
    assert _page_evidence_text("纯正文内容", "", "") == "纯正文内容"
