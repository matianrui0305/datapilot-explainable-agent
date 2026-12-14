from pathlib import Path
import pytest

from app import evidence_router
from app.main import AskRequest, ask
from app.hybrid_orchestrator import task_graph, validate_consistency
from app.open_nl2sql import _normalize_action


def test_evidence_router_prefers_strong_document_over_unsupported_database(monkeypatch):
    monkeypatch.setattr(evidence_router, "match_formula", lambda question: None)
    monkeypatch.setattr(evidence_router, "search", lambda question, limit=3: [
        {"document": "maintenance_faq.json", "lexical_hits": 4, "hybrid_score": 20}
    ])
    decision = evidence_router.decide("设备温度异常应该怎么处理？")
    assert decision["mode"] == "document"
    assert decision["channels"]["database"]["answerable"] is False


def test_evidence_router_selects_hybrid_when_data_and_policy_are_both_required(monkeypatch):
    monkeypatch.setattr(evidence_router, "match_formula", lambda question: None)
    monkeypatch.setattr(evidence_router, "search", lambda question, limit=3: [
        {"document": "metric_definition.md", "lexical_hits": 5, "hybrid_score": 30}
    ])
    decision = evidence_router.decide("2024年华东区销售额是多少，统计口径是什么？")
    assert decision["mode"] == "hybrid"
    assert decision["channels"]["database"]["answerable"] is True
    assert decision["channels"]["document"]["answerable"] is True


@pytest.mark.parametrize("question, expected, value", [
    ("收入1000元、成本700元，毛利率是多少？", "毛利率", "30.0"),
    ("本期收入1200元、基期收入1000元，收入增长率是多少？", "收入增长率", "20.0"),
    ("订单金额1000元、已确认退款80元，净销售额是多少？", "净销售额", "920"),
])
def test_document_formulas_are_callable_from_natural_language(question, expected, value, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_ENABLED", "false")
    body = ask(AskRequest(question=question))
    assert body["mode"] == "calculation"
    assert expected in body["answer"]
    assert value in body["answer"]
    assert body["explanation"]["formula"]["precision"].startswith("Decimal")


def test_formula_missing_parameter_starts_resumable_clarification(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_ENABLED", "false")
    first = ask(AskRequest(question="收入1000元，毛利率是多少？"))
    assert first["mode"] == "clarification"
    second = ask(AskRequest(question="成本700元", conversation_id=first["conversation_id"]))
    assert second["mode"] == "calculation"
    assert "30.00%" in second["answer"]


@pytest.mark.parametrize("question, document", [
    ("设备温度异常应该怎么处理？", "maintenance_faq.json"),
    ("网络中断应该按什么顺序排查？", "maintenance_faq.json"),
    ("DP-G200是什么产品，标准保修期多久？", "product_catalog.csv"),
    ("标准保修期从什么时候开始计算，未经授权改装是否保修？", "service_policy.html"),
])
def test_original_teammate_document_failures_now_route_to_evidence(question, document, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_ENABLED", "false")
    body = ask(AskRequest(question=question))
    assert body["mode"] == "document"
    assert document in [item["document"] for item in body["explanation"]["sources"]]


@pytest.mark.skipif(not (Path(__file__).resolve().parents[1] / "data/ohr_bench/sample.json").exists(), reason="Optional OHR-Bench paper fixture is not distributed")
def test_english_typos_keep_paper_retrievable(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_ENABLED", "false")
    body = ask(AskRequest(question="论文里的retrival-augmented generatoin和self memery有什么关系？"))
    assert body["mode"] == "document"
    assert any("2305.02437" in item["document"] for item in body["explanation"]["sources"])


def test_hybrid_contract_rejects_sql_that_does_not_apply_formula():
    contract = {"canonical_name": "销售额", "formula": "订单金额 - 已确认退款金额", "document": "metric_definition.md"}
    invalid = validate_consistency("SELECT SUM(amount) FROM sales_records", "net_sales", [contract], [])
    valid = validate_consistency("SELECT SUM(amount - refunded) FROM sales_records", "net_sales", [contract], [
        {"document": "metric_definition.md"}
    ])
    assert invalid["status"] == "failed"
    assert valid["status"] == "passed"


def test_hybrid_task_graph_expresses_document_to_sql_dependency():
    graph = task_graph("按文档口径查询销售额")
    assert graph["dependency"] == "document_constrains_sql"
    assert graph["tasks"][1]["depends_on"] == ["document_rule"]


def test_growth_missing_slots_are_not_swallowed_by_document_retrieval():
    decision = evidence_router.decide("增长率是多少？")
    assert decision["mode"] == "data"
    assert decision["channels"]["database"]["kind"] == "clarification_required"


def test_model_action_synonyms_are_normalized_to_protocol():
    assert _normalize_action("查询") == "query"
    assert _normalize_action("ask clarification") == "clarify"
    assert _normalize_action("not-supported") == "unsupported"
