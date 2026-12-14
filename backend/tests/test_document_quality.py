from app.document_quality import assess


def test_short_clean_document_is_simple_and_good():
    quality, complexity = assess([{"page": 1, "text": "设备验收规则要求先完成数据核验，再签署验收报告。" * 3}])
    assert quality["status"] == "good"
    assert complexity["level"] == "simple"
    assert complexity["recommended_chunk_chars"] == 1200


def test_empty_page_and_garbled_character_trigger_explainable_warnings():
    quality, _ = assess([{"page": 1, "text": ""}, {"page": 2, "text": "数据��"}])
    assert quality["status"] == "warning"
    assert quality["empty_pages"] == 1
    assert quality["replacement_chars"] == 2
    assert len(quality["warnings"]) >= 2


def test_long_structured_document_gets_smaller_chunks():
    text = "\n".join(f"## {index}.1 章节\n| 指标 | 数值 |\n| A | {index} |" for index in range(200))
    _, complexity = assess([{"page": index + 1, "text": text} for index in range(5)])
    assert complexity["level"] == "complex"
    assert complexity["recommended_chunk_chars"] == 600


def test_traditional_characters_are_reported_with_simplified_suggestions():
    quality, _ = assess([{"page": 1, "text": "銷售額與退款金額必須以財務確認為準。" * 5}])
    assert any("繁体" in warning for warning in quality["warnings"])
    assert quality["traditional_chars"]["銷→销"] == 5
    assert quality["traditional_chars"]["額→额"] == 10


def test_low_dpi_image_is_flagged():
    quality, _ = assess([{"page": 1, "text": "图文混排说明" * 30,
                          "images": [{"width": 120, "height": 80, "dpi": 72}]}])
    assert any("清晰度" in warning for warning in quality["warnings"])


def test_known_typos_are_suggested_without_rewriting():
    quality, _ = assess([{"page": 1, "text": "客户数量是 59，华冻区销售额为 100。" * 5}])
    assert any("错别字" in warning for warning in quality["warnings"])
    assert quality["typo_suggestions"]["华冻→华东"] == 5
