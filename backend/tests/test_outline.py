from app.outline import extract_outline


def test_numbered_and_markdown_headings_form_hierarchy():
    outline = extract_outline([{
        "page": 1,
        "text": "# 项目方案\n1 总体设计\n1.1 系统架构\n### 关键模块\n正文内容。",
    }])
    assert outline["status"] == "detected"
    assert [item["level"] for item in outline["entries"]] == [1, 1, 2, 3]
    assert outline["max_level"] == 3


def test_irregular_toc_without_dot_leaders_is_detected_by_page_number():
    outline = extract_outline([{
        "page": 2,
        "text": "目录\n建设目标          3\n系统总体设计  7\n2.1 数据接入……12",
    }])
    assert [item["printed_page"] for item in outline["entries"]] == [3, 7, 12]
    assert outline["entries"][0]["method"] == "toc_page_alignment"
    assert outline["irregular"] is True
    assert outline["warnings"]


def test_prose_is_not_misclassified_as_outline():
    outline = extract_outline([{"page": 1, "text": "这是一段普通正文，不应该被识别为标题。"}])
    assert outline["status"] == "not_detected"
    assert outline["entries"] == []
