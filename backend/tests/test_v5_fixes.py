"""v5 交接包回归护栏：重复文本折叠与开放式结果渲染。"""
from app.open_nl2sql import render
from app.question_scope import supported
from app.textnorm import collapse_repetition


def test_repeated_question_is_collapsed():
    unit = "华东区销售额是多少？"
    assert collapse_repetition(unit * 12) == unit
    assert collapse_repetition(unit) == unit


def test_normal_long_question_is_untouched():
    question = "加拿大客户最喜欢哪种音乐类型，按购买数量排名"
    assert collapse_repetition(question) == question


def test_unsupported_country_is_not_silently_accepted():
    assert supported("日本客户数量是多少？") is False
    assert supported("客户数量是多少？") is True


def test_single_column_render_uses_business_value_only():
    assert render([{"customer_count": 0}], "日本客户数量") == "日本客户数量：0。"


def test_multi_column_render_uses_business_labels():
    answer = render([{"genre": "Rock", "quantity": 835}], "结果")
    assert "音乐类型=Rock" in answer and "销量=835" in answer
