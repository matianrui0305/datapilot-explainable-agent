from app.section_chunker import sections
from app.rag import _section_chunks, _rank


def test_separate_sections_keep_parent_path():
    text = "# 设备手册\n背景介绍。\n## 正常操作\n启动电源。\n## 紧急停机\n关闭电源并通知工程师。"
    blocks = sections(text)
    assert blocks[-1]["section_path"] == ["设备手册", "紧急停机"]
    chunks = list(_section_chunks(text))
    assert all(not ("启动电源" in row["content"] and "关闭电源" in row["content"]) for row in chunks)
    candidates = [{"document": "test.md", **row} for row in chunks]
    assert _rank("紧急停机", candidates)[0]["section_path"] == ["设备手册", "紧急停机"]


def test_table_numbers_and_prose_are_not_headings():
    text = "7.4 6.0 to 9.1\n1 此项规定必须确认。\n普通文本。"
    assert sections(text) == [{"text": text, "section_path": []}]


def test_numbered_heading_hierarchy():
    blocks = sections("1 总体设计\n正文。\n1.1 数据接入\n数据库。\n2 验收方案\n验收。")
    assert blocks[1]["section_path"] == ["总体设计", "数据接入"]
    assert blocks[2]["section_path"] == ["验收方案"]
