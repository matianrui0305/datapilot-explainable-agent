"""Build and validate an auditable dependency graph for cross-source answers."""

from __future__ import annotations


def task_graph(question: str, *, data_first: bool = False, formula_from_document: bool = False) -> dict:
    if formula_from_document:
        tasks = [
            {"id": "document_rule", "type": "document", "goal": "取得业务定义或公式", "depends_on": []},
            {"id": "database_values", "type": "database", "goal": "取得公式所需数据", "depends_on": ["document_rule"]},
            {"id": "controlled_calculation", "type": "calculation", "goal": "按文档公式确定性计算", "depends_on": ["document_rule", "database_values"]},
        ]
        dependency = "document_to_sql_to_calculation"
    elif data_first:
        tasks = [
            {"id": "database_entity", "type": "database", "goal": "取得数值或实体", "depends_on": []},
            {"id": "document_fact", "type": "document", "goal": "用数据库实体检索对应规则或说明", "depends_on": ["database_entity"]},
        ]
        dependency = "sql_to_rag"
    else:
        tasks = [
            {"id": "document_rule", "type": "document", "goal": "取得问题要求的定义、口径或依据", "depends_on": []},
            {"id": "database_query", "type": "database", "goal": "执行结构化统计", "depends_on": ["document_rule"]},
        ]
        dependency = "document_constrains_sql"
    return {"question": question, "dependency": dependency, "tasks": tasks}


def validate_consistency(sql: str, intent: str, contracts: list[dict], sources: list[dict]) -> dict:
    """Fail closed for known metric contracts; keep every check inspectable."""
    checks: list[dict] = []
    sql_lower = sql.lower()
    for contract in contracts:
        formula = contract.get("formula")
        if not formula:
            continue
        if intent == "net_sales" and contract.get("canonical_name") in {"销售额", "净销售额"}:
            passed = "amount" in sql_lower and "refunded" in sql_lower and "-" in sql
            checks.append({
                "name": "metric_formula_applied",
                "status": "passed" if passed else "failed",
                "contract": contract["canonical_name"],
                "document": contract["document"],
                "detail": "SQL使用订单金额减退款字段" if passed else "SQL未落实文档中的净销售额公式",
            })
    source_names = {item.get("document") for item in sources}
    for contract in contracts:
        checks.append({
            "name": "contract_source_present",
            "status": "passed" if contract.get("document") in source_names else "not_applicable",
            "document": contract.get("document"),
            "detail": "口径文档已进入答案证据" if contract.get("document") in source_names else "该契约未作为附加文档展示",
        })
    failures = [item for item in checks if item["status"] == "failed"]
    return {"status": "failed" if failures else "passed", "checks": checks,
            "policy": "文档规则必须映射到实际SQL；无合格文档时不得伪造来源"}
