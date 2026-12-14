import pytest

from app.deepseek_client import DeepSeekError
from app.schema_retriever import retrieve
from app.semantic_resolver import resolve


def _complete(result):
    return lambda *args, **kwargs: result


@pytest.mark.parametrize("wording", [
    "加拿大听众最火的曲风", "加拿大听众最顶的曲风", "加拿大听众最吃香的曲风",
    "加拿大听众心头好是哪类歌", "加拿大听众最买账的音乐类型",
])
def test_unbounded_wording_uses_one_candidate_ambiguity_gate(wording):
    result = {
        "metric_candidates": [
            {"id": "sales_volume", "evidence": "可以按购买数量理解"},
            {"id": "sales_revenue", "evidence": "也可以按消费贡献理解"},
        ],
        "entity_candidates": [{"id": "Genre", "evidence": "曲风对应音乐类型"}],
        "field_candidates": [], "operation": {"type": "rank", "top_k": 1},
        "ambiguous_slots": [{"slot": "preference_metric", "candidates": ["sales_volume", "sales_revenue"]}],
        "missing_slots": [], "confidence": 0.91,
    }
    semantics, plan = resolve(wording, retrieve(wording, expanded_k=8), complete=_complete(result))
    assert plan is None
    assert semantics["clarification"]["slot"] == "preference_metric"
    assert len(semantics["clarification"]["options"]) == 2


@pytest.mark.parametrize(("missing", "expected"), [
    (["metric"], "统计指标"), (["dimension"], "分组维度"),
    (["base_period", "current_period"], "基期"), (["entity"], "查询对象"),
])
def test_any_missing_business_slot_is_programmatically_blocked(missing, expected):
    result = {
        "metric_candidates": [], "entity_candidates": [], "field_candidates": [],
        "operation": {"type": "unknown", "top_k": None},
        "ambiguous_slots": [], "missing_slots": missing, "confidence": 0.8,
    }
    semantics, _ = resolve("随意的开放表达", retrieve("客户", expanded_k=8), complete=_complete(result))
    assert semantics["clarification"]["slot"] == "semantic_missing_slots"
    assert expected in semantics["clarification"]["question"]


def test_model_cannot_invent_ontology_candidate():
    result = {
        "metric_candidates": [{"id": "imaginary_metric", "evidence": "模型猜测"}],
        "entity_candidates": [], "field_candidates": [],
        "operation": {"type": "aggregate", "top_k": None},
        "ambiguous_slots": [], "missing_slots": [], "confidence": 0.9,
    }
    with pytest.raises(DeepSeekError, match="业务本体之外"):
        resolve("算一个神秘指标", retrieve("客户", expanded_k=8), complete=_complete(result))


def test_incomplete_valid_json_is_completed_to_safe_clarification():
    calls = []
    def complete(*args, **kwargs):
        calls.append(args[0])
        if len(calls) == 1:
            return {"metric_candidates": [{"id": "sales_volume", "evidence": "按购买量"}]}
        return {
            "metric_candidates": [{"id": "sales_volume", "evidence": "按购买量"}],
            "entity_candidates": [{"id": "Genre", "evidence": "音乐类型"}],
            "field_candidates": [], "operation": {"type": "rank", "top_k": 1},
            "ambiguous_slots": [], "missing_slots": [], "confidence": 0.94,
        }
    semantics, plan = resolve("按购买数量查最喜欢的音乐类型", retrieve("音乐类型", expanded_k=8), complete=complete)
    assert plan is None
    assert semantics["clarification"]["slot"] == "semantic_missing_slots"
    assert semantics["clarification"]["missing"] == ["dimension"]
    assert len(calls) == 1


def test_program_infers_metric_ambiguity_when_model_forgets_to_mark_it():
    result = {
        "metric_candidates": [
            {"id": "sales_volume", "evidence": "可能指购买数量"},
            {"id": "sales_revenue", "evidence": "也可能指消费贡献"},
        ],
        "entity_candidates": [{"id": "Genre", "evidence": "音乐类型"}],
        "field_candidates": [], "operation": {"type": "rank", "top_k": 1},
        "ambiguous_slots": [], "missing_slots": [], "confidence": 0.92,
    }
    semantics, _ = resolve("加拿大听众最中意哪类歌", retrieve("音乐类型", expanded_k=8), complete=_complete(result))
    assert semantics["clarification"]["slot"] == "metric"
    assert {item["value"] for item in semantics["clarification"]["options"]} == {"sales_volume", "sales_revenue"}


def test_explicit_multi_metric_compare_is_not_misclassified_as_ambiguity():
    result = {
        "metric_candidates": [
            {"id": "sales_volume", "evidence": "用户明确要求购买数量"},
            {"id": "sales_revenue", "evidence": "用户明确要求销售额"},
        ],
        "entity_candidates": [{"id": "Genre", "evidence": "音乐类型"}],
        "field_candidates": [], "operation": {"type": "compare", "top_k": None},
        "ambiguous_slots": [], "missing_slots": [], "confidence": 0.96,
    }
    semantics, _ = resolve("对比各音乐类型的购买数量和销售额", retrieve("音乐类型", expanded_k=8), complete=_complete(result))
    assert semantics["clarification"] is None


def test_missing_operation_contract_is_inferred_from_question():
    calls = []
    def complete(*args, **kwargs):
        calls.append(args[0])
        base = {
            "metric_candidates": [{"id": "sales_volume", "evidence": "购买量"}],
            "entity_candidates": [{"id": "Genre", "evidence": "音乐类型"}],
            "field_candidates": [], "ambiguous_slots": [], "missing_slots": [], "confidence": 0.9,
        }
        return base if len(calls) == 1 else {**base, "operation": {"type": "rank", "top_k": 1}}
    semantics, _ = resolve("购买量最高的音乐类型", retrieve("音乐类型", expanded_k=8), complete=complete)
    assert semantics["clarification"] is None
    assert len(calls) == 1
    assert semantics["operation"]["type"] == "rank"


def test_missing_operation_is_inferred_only_from_the_original_question():
    result = {
        "metric_candidates": [{"id": "sales_volume", "evidence": "购买量"}],
        "entity_candidates": [{"id": "Genre", "evidence": "音乐类型"}],
        "field_candidates": [], "ambiguous_slots": [], "missing_slots": [], "confidence": 0.9,
    }
    semantics, _ = resolve("按购买数量查最喜欢的音乐类型", retrieve("音乐类型", expanded_k=8),
                           complete=_complete(result))
    assert semantics["operation"] == {"type": "rank", "top_k": 1}


def test_protocol_bookkeeping_is_derived_without_inventing_candidates():
    result = {
        "metric_candidates": [{"id": "sales_volume", "evidence": "购买量"}],
        "entity_candidates": [{"id": "Genre", "evidence": "音乐类型"}],
        "field_candidates": [], "operation": {"type": "rank", "top_k": 1},
    }
    semantics, _ = resolve("按购买数量查最喜欢的音乐类型", retrieve("音乐类型", expanded_k=8),
                           complete=_complete(result))
    assert semantics["ambiguous_slots"] == []
    assert semantics["missing_slots"] == []
    assert semantics["confidence"] == 0.65


def test_local_protocol_normalizes_common_operation_labels_without_retry():
    result = {
        "metric_candidates": [{"id": "sales_volume", "evidence": "购买量"}],
        "entity_candidates": [{"id": "Genre", "evidence": "音乐类型"}],
        "field_candidates": [], "operation": {"type": "排名", "top_k": 1},
        "ambiguous_slots": [], "missing_slots": [], "confidence": 0.9,
    }
    calls = []
    def complete(*args, **kwargs):
        calls.append(1)
        return result
    semantics, legacy = resolve("最受欢迎的类型", retrieve("音乐类型", expanded_k=8), complete=complete)
    assert legacy is None
    assert semantics["operation"] == {"type": "rank", "top_k": 1}
    assert len(calls) == 1
