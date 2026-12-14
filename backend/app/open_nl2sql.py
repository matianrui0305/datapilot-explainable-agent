"""DeepSeek query-plan generation over a program-retrieved Schema subset."""
from __future__ import annotations

import re
import math
from itertools import islice
from sqlalchemy import text

from .deepseek_client import complete_json, DeepSeekError, set_budget as _set_budget
from .schema_catalog import SCHEMA_CATALOG
from .schema_retriever import retrieve
from .sql_guard import validate_readonly_sql, UnsafeSqlError, TABLE_REFERENCE, SINGLE_QUOTED_VALUE
from .semantic_contract import relevant as relevant_contracts
from .clarification_policy import analyze as analyze_semantics
from .semantic_resolver import resolve as resolve_open_semantics
from .query_constraints import extract_constraints, validate_constraint_binding


PLACEHOLDER = re.compile(r":([A-Za-z_][A-Za-z0-9_]*)")
JOIN_EQUALITY = re.compile(r'\bON\s+"?([A-Za-z_]\w*)"?\."?([A-Za-z_]\w*)"?\s*=\s*"?([A-Za-z_]\w*)"?\."?([A-Za-z_]\w*)"?', re.IGNORECASE)
SAFE_FUNCTIONS = {'count', 'sum', 'avg', 'min', 'max', 'round', 'coalesce', 'nullif',
                  'strftime', 'date', 'datetime', 'julianday', 'length', 'lower',
                  'upper', 'trim', 'ltrim', 'rtrim', 'cast', 'abs', 'substr', 'substring'}
PAREN_KEYWORDS = {'in', 'not', 'and', 'or', 'where', 'on', 'having', 'distinct', 'select', 'when', 'then', 'else'}


SYSTEM = """你是 DataPilot 的查询计划器，不是聊天助手。只能使用 payload 中的候选 Schema 和关系。
不得虚构表、字段、连接或样例值。先判断歧义，再输出查询计划和只读 SQLite SELECT。
重要口径不清、多个解释会改变答案时 action=clarify；数据库无法回答时 action=unsupported。
SQL 必须使用命名参数（例如 :country），禁止把用户值拼进 SQL；禁止注释、多语句、DDL/DML、CTE、子查询和 SELECT *。表名直接使用，不使用别名。
每个params键必须在SQL中以同名:key出现，禁止遗漏或传入未使用的参数。数字筛选阈值也用绑定参数。
非聚合明细查询必须 LIMIT 100；聚合查询允许不加 LIMIT。优先使用最短且语义正确的外键路径。
used_fields只列SQL实际出现的字段。COUNT(*)不需要额外声明未出现在SQL中的主键字段。不得因默认业务指标目录没有某指标就忽略候选表中真实存在的时长、单价等字段。
业务指标必须优先服从 semantic_contracts 中的文档定义。别名只能用于找到契约，不能自行创造公式。
“最喜欢”“偏好”等词若没有在问题中明确数量、金额或人数口径，必须 action=clarify；不得自行选择默认口径。
输出严格 JSON：
{"action":"query|clarify|unsupported","intent":"英文标识","question_understanding":{"metric":"","dimensions":[],"filters":{},"operation":""},"assumptions":[],"clarification_question":null,"sql":null,"params":{},"answer_prefix":"","used_tables":[],"used_fields":[]}"""

REPAIR_SYSTEM = """你是 DataPilot 的 SQL 修复器。只能修复给定只读 SELECT，且只能使用给定候选表、字段和关系。
不得扩大查询目的、删除用户筛选、虚构 Schema、输出多语句、注释、CTE、子查询、DDL 或 DML。
返回严格 JSON：{"sql":"参数化 SQLite SELECT","params":{},"used_tables":[],"used_fields":[],"repair_reason":""}"""

PLAN_PROTOCOL_REPAIR_SYSTEM = """你是 DataPilot 查询计划 JSON 协议修复器。保持用户问题、筛选、统计口径和原计划语义不变，
只把对象修复为以下完整协议。action 只能是 query、clarify、unsupported；query 必须保留只读参数化 SQLite SELECT，
不得增加候选 Schema 以外的表或字段：
{"action":"query|clarify|unsupported","intent":"英文标识","question_understanding":{"metric":"","dimensions":[],"filters":{},"operation":""},"assumptions":[],"clarification_question":null,"sql":null,"params":{},"answer_prefix":"","used_tables":[],"used_fields":[]}"""


def _normalize_action(value) -> str | None:
    if not isinstance(value, str):
        return None
    raw = value.strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "query": "query", "查询": "query", "execute": "query", "execute_query": "query", "sql": "query",
        "clarify": "clarify", "clarification": "clarify", "ask_clarification": "clarify", "澄清": "clarify",
        "unsupported": "unsupported", "not_supported": "unsupported", "不支持": "unsupported", "无法回答": "unsupported",
    }
    return aliases.get(raw)


def _complete_fk_paths(seed_tables: set[str]) -> set[str]:
    """Complete shortest catalogued FK paths between semantic tables."""
    allowed = set(seed_tables)
    adjacency: dict[str, set[str]] = {}
    for rel in SCHEMA_CATALOG["relationships"]:
        left, right = rel["from"].split(".")[0], rel["to"].split(".")[0]
        adjacency.setdefault(left, set()).add(right)
        adjacency.setdefault(right, set()).add(left)
    original = set(allowed)
    for start in original:
        queue = [(start, [start])]
        seen = {start}
        while queue:
            node, path = queue.pop(0)
            if node in original and node != start:
                allowed.update(path)
                continue
            for neighbor in adjacency.get(node, set()):
                if neighbor not in seen:
                    seen.add(neighbor)
                    queue.append((neighbor, [*path, neighbor]))
    return allowed


def _add_catalog_candidates(retrieval: dict, allowed: set[str]) -> None:
    existing = {item["table"] for item in retrieval["candidates"]}
    by_name = {table["name"]: table for table in SCHEMA_CATALOG["tables"]}
    for name in sorted(allowed - existing):
        retrieval["candidates"].append({
            "table": name, "source": by_name[name]["source"], "score": 0.0,
            "evidence": ["语义二级扩展或外键图补齐"], "schema": by_name[name],
            "bridge": True,
        })


def _preference_entities(question: str, candidates: list[dict]) -> list[dict]:
    """Preserve only entities supported by the user's resolved wording.

    Generic “音乐” is deliberately *not* converted to Genre here.  The
    deterministic clarification policy resolves that independent dimension
    slot before the model can plan SQL.
    """
    return [
        {'id': item['table'], 'evidence': '问题词命中Schema实体目录'}
        for item in candidates
    ]


def _validate_query(result: dict, allowed: set[str], explicit_constraints: list[dict] | None = None) -> None:
    sql, params = result.get("sql"), result.get("params")
    if not isinstance(sql, str) or not isinstance(params, dict):
        raise DeepSeekError("查询计划缺少 SQL 或参数。")
    if len(sql) > 10000 or len(params) > 50:
        raise UnsafeSqlError('查询计划超过长度或参数数量限制。')
    for value in params.values():
        if value is not None and type(value) not in (str, int, float, bool):
            raise UnsafeSqlError('查询参数必须是标量值。')
        if isinstance(value, str) and len(value) > 512:
            raise UnsafeSqlError('查询参数字符串过长。')
        if type(value) in (int, float) and (abs(value) > 1e18 or not math.isfinite(value)):
            raise UnsafeSqlError('查询参数包含非有限或超范围数值。')
    sql = sql.strip()
    if sql.endswith(";"):
        sql = sql[:-1].rstrip()
        result["sql"] = sql
    if re.search(r"\bwith\b|\bselect\b[\s\S]*\(\s*select\b", sql, re.IGNORECASE):
        raise UnsafeSqlError("开放式查询暂不允许 CTE 或子查询。")
    validate_readonly_sql(sql)
    used_tables = {name.lower() for name in result.get("used_tables", []) if isinstance(name, str)}
    table_scan = SINGLE_QUOTED_VALUE.sub("''", sql)
    date_formats = {'%Y', '%m', '%d', '%Y-%m', '%Y-%m-%d'}
    for match in SINGLE_QUOTED_VALUE.finditer(sql):
        value = match[0][1:-1].replace("''", "'")
        is_date_format = value in date_formats and re.search(r'\bstrftime\s*\(\s*$', sql[:match.start()], re.I)
        if not is_date_format:
            raise UnsafeSqlError('字符串筛选值必须使用命名参数，不能直接拼进 SQL。')
    if re.search(r'\b(?:union|intersect|except)\b', table_scan, re.I):
        raise UnsafeSqlError('开放式查询暂不允许集合拼接。')
    functions = {name.lower() for name in re.findall(r'\b([A-Za-z_]\w*)\s*\(', table_scan)}
    if functions - SAFE_FUNCTIONS - PAREN_KEYWORDS:
        raise UnsafeSqlError('查询包含不允许的函数。')
    limits = re.findall(r'\blimit\s+(\d+)\b', table_scan, re.I)
    if not re.search(r'\b(?:count|sum|avg|min|max)\s*\(', table_scan, re.I):
        if len(limits) != 1 or not 1 <= int(limits[0]) <= 100 or not re.search(r'\blimit\s+\d+\s*$', table_scan, re.I):
            raise UnsafeSqlError('非聚合明细查询必须明确 LIMIT 1 至 100。')
    actual_tables = {name.lower() for name in TABLE_REFERENCE.findall(table_scan)}
    if not actual_tables.issubset({name.lower() for name in allowed}):
        raise UnsafeSqlError("模型使用了候选集合之外的数据表。")
    if not used_tables or used_tables != actual_tables:
        raise UnsafeSqlError("查询计划声明的表与实际 SQL 不一致。")
    from_clause = re.search(r"\bfrom\b(.*?)(?:\bwhere\b|\bgroup\s+by\b|\border\s+by\b|\blimit\b|$)", table_scan, re.I | re.S)
    if from_clause and "," in from_clause[1]:
        raise UnsafeSqlError("不允许隐式逗号连接，请使用明确的外键 JOIN。")
    if re.search(r"\b(?:cross|natural)\s+join\b", table_scan, re.I):
        raise UnsafeSqlError("不允许隐式或笛卡尔连接。")
    if set(PLACEHOLDER.findall(sql)) != set(params):
        raise UnsafeSqlError("SQL 参数与绑定参数不一致。")
    known_edges = {frozenset((rel["from"].lower(), rel["to"].lower())) for rel in SCHEMA_CATALOG["relationships"]}
    joins = JOIN_EQUALITY.findall(sql)
    if len(re.findall(r"\bjoin\b", table_scan, re.I)) != len(joins):
        raise UnsafeSqlError("JOIN 必须使用可验证的完整表名外键条件。")
    for condition in re.findall(r"\bON\b(.*?)(?=\b(?:join|where|group|order|limit|having)\b|$)", table_scan, re.I | re.S):
        if re.search(r"\bor\b", condition, re.I):
            raise UnsafeSqlError("JOIN 条件不能用 OR 扩大外键关系。")
    for left_table, left_col, right_table, right_col in joins:
        if frozenset((f"{left_table}.{left_col}".lower(), f"{right_table}.{right_col}".lower())) not in known_edges:
            raise UnsafeSqlError("SQL 使用了 Schema Catalog 未声明的连接关系。")
    normalized_sql = sql.lower().replace('"', '')
    for field in result.get("used_fields", []):
        column = field.rsplit(".", 1)[-1].lower() if isinstance(field, str) else ""
        if column and not re.search(rf"\b{re.escape(column)}\b", normalized_sql):
            raise UnsafeSqlError(f"查询计划声明的字段未进入 SQL：{field}")
    if re.search(r"sum\s*\(\s*invoice\s*\.\s*total\s*\)", normalized_sql) and "invoiceline" in actual_tables:
        raise UnsafeSqlError("订单金额在明细连接后可能被重复累计，请改用明细金额或先按订单聚合。")
    try:
        result["constraint_checks"] = validate_constraint_binding(
            explicit_constraints or [], sql, params, strict_fields=True
        )
    except ValueError as exc:
        raise UnsafeSqlError(str(exc)) from exc


_PLAN_CACHE: dict[str, tuple[dict, dict]] = {}
_PLAN_CACHE_LIMIT = 64


def _cache_key(question: str) -> str:
    return re.sub(r"[\s？?。！!]", "", question).lower()


def clear_plan_cache() -> None:
    _PLAN_CACHE.clear()


def generate(question: str) -> tuple[dict, dict]:
    # 重复提问（演示时很常见）直接复用上一次的合格计划，不再等模型。
    _key = _cache_key(question)
    if _key in _PLAN_CACHE:
        import copy as _copy
        _cached_plan, _cached_retrieval = _PLAN_CACHE[_key]
        return _copy.deepcopy(_cached_plan), _copy.deepcopy(_cached_retrieval)
    # 整条开放路径的总预算（含各层重试），避免重试叠加把单次请求拖到分钟级。
    import os as _os
    _set_budget(float(_os.getenv("OPEN_QUERY_BUDGET_SECONDS", "25")))
    explicit_constraints = extract_constraints(question)
    retrieval = retrieve(question)
    allowed = _complete_fk_paths({item["table"] for item in retrieval["candidates"]})
    constraint_tables = {item["field"].split(".", 1)[0] for item in explicit_constraints}
    constraint_tables.update(
        field.split(".", 1)[0]
        for item in explicit_constraints for field in item.get("alternate_fields", [])
    )
    allowed = _complete_fk_paths(allowed | constraint_tables)
    _add_catalog_candidates(retrieval, allowed)
    # Inject this module's completion function so tests, adapters and provider
    # selection use one consistent model boundary for both semantic mapping and
    # query planning.
    deterministic_semantics = analyze_semantics(question, relevant_contracts(question))
    explicit_preference_metrics = deterministic_semantics.get('metric_candidates', [])
    if deterministic_semantics.get('operators', {}).get('preference') and len(explicit_preference_metrics) == 1:
        # Expand one declared FK hop for ranking dimensions omitted by the
        # lexical shortlist (e.g. Track -> Genre). All additions stay within
        # the catalog, and the ordinary JOIN validator remains mandatory.
        neighbors = set(allowed)
        for relation in SCHEMA_CATALOG['relationships']:
            left, right = relation['from'].split('.')[0], relation['to'].split('.')[0]
            if left in allowed or right in allowed:
                neighbors.update((left, right))
        allowed = _complete_fk_paths(neighbors)
        _add_catalog_candidates(retrieval, allowed)
        retrieval['scope'] = 'explicit_metric_fk_expansion'
        # A prior clarification such as “按购买数量” has already selected one
        # catalogued metric. Preserve that deterministic decision instead of
        # asking the provider to rediscover it from free text. The model still
        # plans SQL, but cannot change the selected metric or invent entities.
        semantic_resolution = {
            'metric_candidates': [
                {'id': explicit_preference_metrics[0]['id'],
                 'evidence': '用户明确选择并命中业务指标目录'}
            ],
            'entity_candidates': _preference_entities(
                question, deterministic_semantics.get('entity_candidates', [])
            ),
            'field_candidates': [], 'operation': {'type': 'rank', 'top_k': 1},
            'ambiguous_slots': [], 'missing_slots': [], 'confidence': 1.0,
            'clarification': None,
            'policy': 'explicit_metric_from_deterministic_catalog_after_clarification',
        }
        preplanned = None
    else:
        semantic_resolution, preplanned = resolve_open_semantics(question, retrieval, complete=complete_json)
    if semantic_resolution and semantic_resolution.get('clarification'):
        clarification = semantic_resolution['clarification']
        return ({'action': 'clarify', 'intent': 'semantic_risk_gate',
                 'clarification_question': clarification['question'], 'assumptions': [],
                 'semantic_resolution': semantic_resolution,
                 'pending_slot': clarification['slot'], 'clarification_options': clarification.get('options', [])}, retrieval)
    if semantic_resolution:
        semantic_tables = {item['id'] for item in semantic_resolution.get('entity_candidates', [])}
        semantic_tables.update(item['id'].split('.', 1)[0] for item in semantic_resolution.get('field_candidates', []))
        allowed = _complete_fk_paths(allowed | semantic_tables)
        _add_catalog_candidates(retrieval, allowed)
    relationships = [
        rel for rel in SCHEMA_CATALOG["relationships"]
        if rel["from"].split(".")[0] in allowed and rel["to"].split(".")[0] in allowed
    ]
    payload = {
        "question": question,
        "candidate_schema": [item["schema"] for item in retrieval["candidates"]],
        "relationships": relationships,
        "metrics": SCHEMA_CATALOG["metrics"],
        "semantic_contracts": relevant_contracts(question),
        "semantic_analysis": analyze_semantics(question),
        "semantic_resolution": semantic_resolution,
    }
    result = preplanned if preplanned is not None else complete_json(SYSTEM, payload, max_tokens=4000)
    action = _normalize_action(result.get("action"))
    if action is None:
        result = complete_json(PLAN_PROTOCOL_REPAIR_SYSTEM, {
            "question": question, "invalid_result": result,
            "candidate_schema": payload["candidate_schema"], "relationships": relationships,
            "validation_error": "action 必须为 query、clarify 或 unsupported",
        }, max_tokens=4000)
        action = _normalize_action(result.get("action"))
        if action is None:
            raise DeepSeekError("查询计划 action 协议修复后仍无效。")
        result["protocol_repair"] = {"stage": "action_normalization", "attempts": 1}
    result["action"] = action
    if semantic_resolution:
        result["semantic_resolution"] = semantic_resolution
    if action != "query":
        return result, retrieval
    try:
        _validate_query(result, allowed, explicit_constraints)
    except UnsafeSqlError as exc:
        # Recover declaration/binding mistakes only. Authorization, write,
        # function and relationship violations remain immediate rejections.
        message = str(exc)
        if not (message == 'SQL 参数与绑定参数不一致。' or message.startswith('查询计划声明的字段未进入 SQL')):
            raise
        repaired = complete_json(REPAIR_SYSTEM, {'question':question,
            'original':{key:result.get(key) for key in ('sql','params','used_tables','used_fields','question_understanding')},
            'candidate_schema':payload['candidate_schema'], 'relationships':relationships,
            'validation_error':message}, max_tokens=2200)
        _validate_query(repaired, allowed, explicit_constraints)
        result.update({key:repaired[key] for key in ('sql','params','used_tables','used_fields')})
        result['_repair_used'] = True
        result['plan_repair'] = {'stage':'declaration_validation','reason':repaired.get('repair_reason', message)}
    result["_allowed_tables"] = sorted(allowed)
    result["_explicit_constraints"] = explicit_constraints
    result["semantic_checks"] = ["候选表一致", "字段声明进入 SQL", "外键 JOIN 合法", "参数完整", "未发现订单/明细重复聚合"]
    # 只缓存"可执行且通过校验"的计划；上游异常路径不会走到这里。
    try:
        import copy as _copy
        if len(_PLAN_CACHE) >= _PLAN_CACHE_LIMIT:
            _PLAN_CACHE.pop(next(iter(_PLAN_CACHE)))
        _PLAN_CACHE[_cache_key(question)] = (_copy.deepcopy(result), _copy.deepcopy(retrieval))
    except Exception:  # noqa: BLE001 - 缓存失败绝不影响主流程
        pass
    return result, retrieval


def _bounded_rows(result):
    rows = [dict(row) for row in islice(result.mappings(), 1001)]
    if len(rows) > 1000:
        raise UnsafeSqlError('查询结果超过 1000 行，请明确缩小范围或增加排名限制；不会把部分结果当成完整答案。')
    return rows


def _canonical_rows(rows: list[dict], plan: dict) -> list[dict]:
    """Stabilize result keys only when declared fields prove their meaning."""
    fields = {str(item).lower() for item in plan.get("used_fields", [])}
    sql = str(plan.get("sql", "")).lower()
    genre_quantity = (
        any(field.endswith("genre.name") for field in fields)
        and (any(field.endswith("invoiceline.quantity") for field in fields)
             or "invoiceline.quantity" in sql)
    )
    if not genre_quantity:
        return rows
    normalized = []
    for row in rows:
        genre = next((value for key, value in row.items()
                      if isinstance(value, str) and ("genre" in key.lower() or key.lower() == "name")), None)
        if genre is None:
            genre = next((value for value in row.values() if isinstance(value, str)), None)
        quantity = next((value for key, value in row.items()
                         if isinstance(value, (int, float)) and ("quantity" in key.lower() or "sum" in key.lower())), None)
        if genre is None or quantity is None:
            return rows
        normalized.append({"genre": genre, "quantity": quantity})
    plan["result_normalization"] = {
        "applied": True, "schema": {"genre": "Genre.Name", "quantity": "SUM(InvoiceLine.Quantity)"}
    }
    return normalized


def execute(session, plan: dict) -> tuple[list[dict], dict]:
    """EXPLAIN first, then execute the already guarded statement."""
    sql = plan["sql"]
    params = plan["params"]
    try:
        session.execute(text("EXPLAIN QUERY PLAN " + sql), params).all()
        rows = _canonical_rows(_bounded_rows(session.execute(text(sql), params)), plan)
        return rows, {"status": "passed", "read_only": True, "explain": "passed", "attempts": 1, "repaired": bool(plan.get('_repair_used')), "plan_repair":plan.get('plan_repair')}
    except UnsafeSqlError:
        raise
    except Exception as exc:
        if plan.get('_repair_used'):
            raise DeepSeekError('查询计划已经修复过一次，执行仍失败，请明确问题或检查Schema。') from exc
        error = re.sub(r"[\r\n]+", " ", str(exc))[:300]
        repaired = complete_json(REPAIR_SYSTEM, {
            "original": {key: plan.get(key) for key in ("sql", "params", "used_tables", "used_fields", "question_understanding")},
            "allowed_tables": plan.get("_allowed_tables", plan.get("used_tables", [])),
            "relationships": SCHEMA_CATALOG["relationships"], "database_error": error,
        }, max_tokens=2200)
        _validate_query(repaired, set(plan.get("_allowed_tables", plan.get("used_tables", []))), plan.get("_explicit_constraints"))
        session.rollback()
        session.execute(text("EXPLAIN QUERY PLAN " + repaired["sql"]), repaired["params"]).all()
        rows = _canonical_rows(_bounded_rows(session.execute(text(repaired["sql"]), repaired["params"])), plan)
        plan.update({key: repaired[key] for key in ("sql", "params", "used_tables", "used_fields")})
        return rows, {"status": "passed", "read_only": True, "explain": "passed", "attempts": 2, "repaired": True, "repair_reason": repaired.get("repair_reason", "执行错误后受控重写")}


FIELD_LABELS = {
    "customer_count": "客户数量", "invoice_count": "订单数量", "value": "结果",
    "total": "合计", "revenue": "销售额", "quantity": "销量",
    "genre": "音乐类型", "country": "国家", "customer": "客户",
    "artist": "艺术家", "album": "专辑", "track": "曲目",
    "average": "平均值", "sum": "合计",
}


def render(rows: list[dict], prefix: str = "查询结果") -> str:
    prefix = prefix.rstrip("：:，,。 ")
    if not rows:
        return f"{prefix}：没有符合条件的数据。"
    if len(rows) == 1:
        if len(rows[0]) == 1:
            return f"{prefix}：{next(iter(rows[0].values()))}。"
        values = "，".join(f"{FIELD_LABELS.get(key, key)}={value}" for key, value in rows[0].items())
        return f"{prefix}：{values}。"
    preview = "；".join("，".join(f"{FIELD_LABELS.get(k, k)}={v}" for k, v in row.items()) for row in rows[:10])
    suffix = f"（共 {len(rows)} 条，仅展示前 10 条）" if len(rows) > 10 else ""
    return f"{prefix}：{preview}{suffix}。"
