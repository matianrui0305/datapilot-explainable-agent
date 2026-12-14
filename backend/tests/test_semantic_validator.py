import pytest

from app.elements import extract_elements
from app.nl2sql import SqlPlan, plan
from app.semantic_validator import PlanSemanticError, validate_plan


def test_valid_plan_preserves_year_region_and_metric():
    question = "华东区 2024 年销售额是多少？"
    report = validate_plan(extract_elements(question), plan(question))
    assert report["status"] == "passed"
    assert {item["name"] for item in report["checks"]} >= {"time_filter", "region_filter", "metric_alignment", "parameterization"}


def test_dropped_region_is_rejected_before_execution():
    question = "华东区 2024 年销售额是多少？"
    tampered = SqlPlan(
        "SELECT SUM(amount - refunded) FROM sales_records WHERE strftime('%Y', order_date) = :year",
        {"year": "2024"}, "net_sales", "{value}",
    )
    with pytest.raises(PlanSemanticError, match="区域 华东"):
        validate_plan(extract_elements(question), tampered)


def test_ranking_question_cannot_use_plain_aggregate_intent():
    question = "2024 年各区域销售额排名"
    tampered = SqlPlan(
        "SELECT SUM(amount - refunded) FROM sales_records WHERE strftime('%Y', order_date) = :year",
        {"year": "2024"}, "net_sales", "{value}",
    )
    with pytest.raises(PlanSemanticError, match="排序类"):
        validate_plan(extract_elements(question), tampered)
