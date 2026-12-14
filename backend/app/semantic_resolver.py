"""Open-language normalization into a bounded business ontology.

The model may recognize typos, slang and paraphrases, but it can only point to
catalogued metric/table/field identifiers.  Program logic, not the model,
decides whether multiple candidates require clarification.
"""
from __future__ import annotations

import re

from .deepseek_client import complete_json, DeepSeekError
from .schema_catalog import SCHEMA_CATALOG
from .clarification_policy import analyze as deterministic_analyze


SYSTEM = """你是企业问数语义候选生成器，不是SQL生成器。理解错字、同义词、缩写、黑话和俗语，
但只能从 payload.ontology 中返回候选 id，禁止发明指标、表或字段。
目标不是替用户选一个答案，而是保留所有合理解释。一个口语表达若可对应多个口径，必须全部列出并写入 ambiguous_slots。
缺少计算必需的指标、实体、分组维度、基期、本期或Top-K时写入 missing_slots。
输出严格JSON：
{"metric_candidates":[{"id":"","evidence":""}],"entity_candidates":[{"id":"","evidence":""}],
"field_candidates":[{"id":"Table.Field","evidence":""}],"operation":{"type":"aggregate|rank|compare|detail|unknown","top_k":null},
"ambiguous_slots":[{"slot":"metric|entity|dimension|time|preference_metric","candidates":["id"]}],
"missing_slots":[],"confidence":0.0}。confidence 为 0 到 1。不要输出 action、SQL 或答案。"""

REPAIR_SYSTEM = """你是语义候选 JSON 协议修复器。根据 ontology 和 validation_error，
把 invalid_result 补成下列完整结构，但不得增加 ontology 之外的 id，不得擅自删除合理候选，
不得把歧义替用户选成唯一答案，不生成 SQL：
{"metric_candidates":[{"id":"","evidence":""}],"entity_candidates":[{"id":"","evidence":""}],
"field_candidates":[{"id":"Table.Field","evidence":""}],
"operation":{"type":"aggregate|rank|compare|detail|unknown","top_k":null},
"ambiguous_slots":[],"missing_slots":[],"confidence":0.0}。只返回严格 JSON。"""

ALLOWED_MISSING = {"metric", "entity", "dimension", "time", "base_period", "current_period", "top_k", "filter"}
ALLOWED_AMBIGUOUS = {"metric", "entity", "dimension", "time", "preference_metric", "filter", "operation"}
ALLOWED_OPERATIONS = {"aggregate", "rank", "compare", "detail", "unknown"}
OPERATION_ALIASES = {
    "聚合": "aggregate", "统计": "aggregate", "汇总": "aggregate", "aggregation": "aggregate",
    "排名": "rank", "排序": "rank", "排行": "rank", "ranking": "rank", "top": "rank",
    "比较": "compare", "对比": "compare", "comparison": "compare",
    "明细": "detail", "列表": "detail", "查询明细": "detail", "list": "detail",
    "未知": "unknown", "不确定": "unknown",
}


def _ontology(retrieval: dict) -> dict:
    primary = {item["table"] for item in retrieval.get("candidates", [])}
    # The first retriever remains a small, fast shortlist.  The semantic stage
    # may also select from the complete *catalogued* schema as a bounded second
    # tier, which prevents new slang from being limited by literal aliases.
    tables = [
        {**table, "retrieval_tier": "primary" if table["name"] in primary else "catalog_expansion"}
        for table in SCHEMA_CATALOG.get("tables", [])
    ]
    fields = [
        {"id": f"{table['name']}.{column['name']}", "meaning": column.get("meaning"),
         "aliases": column.get("aliases", []), "sample_values": column.get("sample_values", [])}
        for table in tables for column in table.get("columns", [])
    ]
    derived = [
        {"id": f"count_{table['name'].lower()}", "business_name": f"{table.get('meaning', table['name'])}数量",
         "source": table.get("source"), "expression": f"COUNT({table['name']})"}
        for table in tables
    ]
    metrics = [
        {"id": item["name"], "business_name": item.get("business_name", item["name"]),
         "aliases": item.get("aliases", []), "source": item.get("source"),
         "expression": item.get("expression"), "required_tables": item.get("required_tables", [])}
        for item in SCHEMA_CATALOG.get("metrics", [])
    ]
    return {
        "metrics": [*metrics, *derived],
        "entities": [{"id": table["name"], "meaning": table.get("meaning"),
                      "aliases": table.get("aliases", []), "retrieval_tier": table["retrieval_tier"]}
                     for table in tables],
        "fields": fields,
    }


def _ids(items) -> list[str]:
    if not isinstance(items, list):
        raise DeepSeekError("语义候选必须是数组。")
    values = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise DeepSeekError("语义候选格式无效。")
        values.append(item["id"])
    return values


def _clarification(result: dict, labels: dict[str, str]) -> dict | None:
    ambiguous = result.get("ambiguous_slots", [])
    missing = result.get("missing_slots", [])
    confidence = result.get("confidence")
    if not isinstance(ambiguous, list) or not isinstance(missing, list) or type(confidence) not in (int, float):
        raise DeepSeekError("语义解析缺少歧义、槽位或置信度字段。")
    if not 0 <= float(confidence) <= 1 or any(slot not in ALLOWED_MISSING for slot in missing):
        raise DeepSeekError("语义解析置信度或缺失槽位无效。")

    for item in ambiguous:
        if not isinstance(item, dict) or not isinstance(item.get("slot"), str) or not isinstance(item.get("candidates"), list):
            raise DeepSeekError("语义歧义格式无效。")
        if item["slot"] not in ALLOWED_AMBIGUOUS:
            raise DeepSeekError("语义歧义槽位不在允许范围内。")
        candidates = item["candidates"]
        if len(candidates) > 1:
            options = [{"value": value, "label": labels[value]} for value in candidates]
            return {"slot": item["slot"], "options": options,
                    "question": f"这个表达可能对应多个业务含义，请选择：{'、'.join(option['label'] for option in options)}。",
                    "reason": "开放表达映射到多个目录内候选，程序禁止模型擅自选择。"}
    if missing:
        translated = {"metric": "统计指标", "entity": "查询对象", "dimension": "分组维度", "time": "时间范围",
                      "base_period": "基期", "current_period": "本期", "top_k": "返回数量", "filter": "筛选条件"}
        return {"slot": "semantic_missing_slots", "options": [],
                "question": "请补充：" + "、".join(translated[item] for item in missing) + "。",
                "reason": "开放表达缺少执行查询所需的信息。", "missing": missing}
    if float(confidence) < 0.55:
        return {"slot": "semantic_low_confidence", "options": [],
                "question": "我还不能把这个说法唯一对应到现有业务指标或字段，请补充正式指标名称和查询对象。",
                "reason": "开放表达到业务本体的映射置信度不足。"}
    return None


def _validated(result: dict, ontology: dict, question: str = "") -> dict:
    metric_ids = {item["id"] for item in ontology["metrics"]}
    entity_ids = {item["id"] for item in ontology["entities"]}
    field_ids = {item["id"] for item in ontology["fields"]}
    chosen_metrics = _ids(result.get("metric_candidates", []))
    chosen_entities = _ids(result.get("entity_candidates", []))
    chosen_fields = _ids(result.get("field_candidates", []))
    if not set(chosen_metrics) <= metric_ids or not set(chosen_entities) <= entity_ids or not set(chosen_fields) <= field_ids:
        raise DeepSeekError("语义解析引用了业务本体之外的候选。")

    # A model often keeps several semantically plausible candidates even when
    # the question contains enough catalogue evidence to select one.  Reuse
    # the deterministic alias/source/grain scoring already used by the risk
    # policy.  Only collapse a unique highest score, and never collapse a
    # preference wording whose competing measures can change the ranking.
    deterministic = deterministic_analyze(question)
    scored = [item for item in deterministic.get("metric_candidates", []) if item["id"] in chosen_metrics]
    preference_wording = bool(re.search(r"最喜欢|偏好|最受欢迎|最好卖|最畅销|最热门|心头好|吃香|买账", question))
    if len(chosen_metrics) > 1 and not preference_wording and scored:
        top_score = scored[0]["score"]
        winners = [item for item in scored if item["score"] == top_score]
        if len(winners) == 1:
            winner = winners[0]["id"]
            result["metric_candidates"] = [
                item for item in result.get("metric_candidates", []) if item.get("id") == winner
            ]
            chosen_metrics = [winner]
            result["deterministic_resolution"] = {
                "slot": "metric", "selected": winner,
                "reason": "业务目录字面别名、来源提示和粒度提示形成唯一最高分。",
                "candidates": scored,
            }

    labels = {item["id"]: item.get("business_name", item["id"]) for item in ontology["metrics"]}
    labels.update({item["id"]: item.get("meaning") or item["id"] for item in ontology["entities"]})
    labels.update({item["id"]: item.get("meaning") or item["id"] for item in ontology["fields"]})

    operation = result.get("operation")
    if isinstance(operation, str):
        operation = {"type": operation, "top_k": None}
        result["operation"] = operation
    if isinstance(operation, dict):
        raw_type = str(operation.get("type", "")).strip().lower()
        normalized_type = OPERATION_ALIASES.get(raw_type, raw_type)
        if normalized_type not in ALLOWED_OPERATIONS:
            for marker, canonical in (("排名", "rank"), ("排序", "rank"), ("排行", "rank"),
                                      ("rank", "rank"), ("top", "rank"),
                                      ("聚合", "aggregate"), ("统计", "aggregate"),
                                      ("aggregate", "aggregate"), ("比较", "compare"),
                                      ("对比", "compare"), ("compar", "compare"),
                                      ("明细", "detail"), ("列表", "detail"), ("detail", "detail")):
                if marker in raw_type:
                    normalized_type = canonical
                    break
        operation["type"] = normalized_type
        operation.setdefault("top_k", None)
    if not isinstance(operation, dict) or operation.get("type") not in ALLOWED_OPERATIONS:
        if re.search(r"最喜欢|偏好|最受欢迎|最好卖|最畅销|最热门|最高|最多|最低|最少|排名|排行|前\s*\d+|心头好|吃香", question):
            inferred = "rank"
        elif re.search(r"比较|对比|分别", question):
            inferred = "compare"
        elif re.search(r"哪些|明细|列表|记录", question):
            inferred = "detail"
        elif re.search(r"多少|总(?:数|额|量)?|平均|数量|金额|销售额", question):
            inferred = "aggregate"
        else:
            inferred = "unknown"
        operation = {"type": inferred, "top_k": 1 if inferred == "rank" else None}
        result["operation"] = operation
    if not isinstance(operation, dict) or operation.get("type") not in ALLOWED_OPERATIONS:
        raise DeepSeekError("语义解析缺少有效的操作类型。")
    top_k = operation.get("top_k")
    if top_k is not None and (type(top_k) is not int or not 1 <= top_k <= 100):
        raise DeepSeekError("语义解析的 Top-K 超出允许范围。")

    # Complete omitted protocol bookkeeping deterministically.  This never
    # invents an ontology candidate: absent candidates become missing slots,
    # while multiple metric candidates are still forced into clarification.
    if "ambiguous_slots" not in result:
        result["ambiguous_slots"] = []
    if "missing_slots" not in result:
        missing = []
        if operation["type"] in {"aggregate", "rank", "compare"} and not chosen_metrics:
            missing.append("metric")
        if operation["type"] == "rank" and not chosen_entities and not chosen_fields:
            missing.append("dimension")
        if operation["type"] == "detail" and not chosen_entities and not chosen_fields:
            missing.append("entity")
        result["missing_slots"] = missing
    if "confidence" not in result:
        result["confidence"] = 0.65 if (chosen_metrics or chosen_entities or chosen_fields) and operation["type"] != "unknown" else 0.0

    # Do not rely on the model remembering to populate ambiguous_slots.  For a
    # single aggregate/ranking/detail request, multiple metric candidates are
    # competing interpretations and can change the result.  A true multi-
    # metric request must be classified as compare before it can proceed.
    ambiguities = result.get("ambiguous_slots")
    if isinstance(ambiguities, list) and len(set(chosen_metrics)) > 1 and operation["type"] != "compare":
        already_marked = any(
            isinstance(item, dict) and item.get("slot") in {"metric", "preference_metric"}
            for item in ambiguities
        )
        if not already_marked:
            ambiguities.append({"slot": "metric", "candidates": list(dict.fromkeys(chosen_metrics))})
    for ambiguity in result.get("ambiguous_slots", []):
        # 防御：模型偶尔把 ambiguous_slots 的元素返回成字符串而不是对象，
        # 直接 .get() 会抛 AttributeError 并变成 HTTP 500。
        if not isinstance(ambiguity, dict):
            continue
        candidates = ambiguity.get("candidates")
        if not isinstance(candidates, list):
            continue
        if any(value not in labels for value in candidates):
            raise DeepSeekError("语义歧义引用了业务本体之外的候选。")
    result["clarification"] = _clarification(result, labels)
    result["policy"] = "open_language_to_bounded_ontology_then_programmatic_risk_gate"
    return result


def resolve(question: str, retrieval: dict, complete=None) -> tuple[dict | None, dict | None]:
    """Return (validated semantics, legacy prebuilt plan).

    The second value keeps older tests/adapters compatible when their mocked
    provider returns a complete plan to the resolver call.
    """
    ontology = _ontology(retrieval)
    completion = complete or complete_json
    result = completion(SYSTEM, {"question": question, "ontology": ontology}, max_tokens=1600)
    if result.get("action") in {"query", "clarify", "unsupported"}:
        return None, result
    try:
        return _validated(result, ontology, question), None
    except DeepSeekError as first_error:
        repaired = completion(REPAIR_SYSTEM, {
            "question": question, "ontology": ontology,
            "invalid_result": result, "validation_error": str(first_error),
        }, max_tokens=1800)
        try:
            return _validated(repaired, ontology, question), None
        except DeepSeekError as retry_error:
            raise DeepSeekError(f"语义协议修复重试失败：{retry_error}") from first_error

