from app.answerability import check
from app.clarification_policy import required_clarification
from app.evidence_router import decide
from app.formula_query import resolve
from app.intent_patterns import parse_music_analysis, parse_customer_count
from app.nl2sql import plan


def test_explicit_music_semantics_compile_without_reasking_metric():
    questions = (
        "加拿大销量前三的音乐类型是什么？",
        "加拿大客户在哪种音乐类型上消费金额最高？",
        "按购买客户人数计算，加拿大最受欢迎的音乐类型是什么？",
    )
    for question in questions:
        parsed = parse_music_analysis(question)
        assert parsed is not None
        assert required_clarification(question, []) is None
        sql_plan = plan(question)
        assert sql_plan.intent.endswith("_ranking")
        assert sql_plan.params == {"country": "Canada"}
        assert ":country" in sql_plan.sql


def test_alias_customer_count_is_not_confused_with_purchase_quantity():
    assert parse_customer_count("加拿大用户有几个？")["country"] == "Canada"
    assert required_clarification("加拿大用户有几个？", []) is None
    assert required_clarification("加拿大客户最喜欢哪种音乐，按购买数量", [])["slot"] == "preference_dimension"


def test_formula_concept_question_routes_to_documents_but_values_calculate():
    question = "退款申请还没确认时要不要计入净销售额？"
    assert resolve(question) is None
    assert decide(question)["mode"] == "document"
    calculated = resolve("订单金额1000元，已确认退款80元，净销售额是多少？")
    assert calculated and calculated["status"] == "calculated"
    assert float(calculated["result"]) == 920.0


def test_schema_answerability_explains_missing_salary_field():
    result = check("每位员工今年的工资是多少？")
    assert result is not None
    assert result["table"] == "Employee"
    assert "没有工资/薪资字段" in result["reason"]


def test_year_chinook_revenue_has_bound_time_parameter():
    sql_plan = plan("2024年Chinook音乐商店的销售额是多少？")
    assert sql_plan.params == {"year": "2024"}
    assert ":year" in sql_plan.sql
