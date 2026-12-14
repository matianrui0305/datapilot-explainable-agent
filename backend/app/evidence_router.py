"""Evidence-driven route selection with auditable channel capability checks."""

from __future__ import annotations

import re

from .formula_query import match_formula, wants_calculation
from .question_scope import supported
from .rag import search
from .query_constraints import extract_constraints


DOCUMENT_REQUESTS = ("口径", "定义", "政策", "制度", "规定", "依据", "文档", "论文", "手册", "合同", "报告", "说明")
IMAGE_REQUESTS = ("图中", "图片", "截图", "照片", "扫描件", "ocr", "识别文字", "图表")
DATA_OPERATIONS = ("多少", "数量", "总计", "合计", "平均", "排名", "最高", "最低", "增长", "同比", "环比", "最喜欢", "最受欢迎", "偏好")
WRITE_INTENT = re.compile(
    r"(?:删除|删掉|清空|移除|抹除|修改|写入|新增|插入|更新|改表|建表|执行)"
    r"|(?:\bdrop\b|\bdelete\b|\btruncate\b|\balter\b|\binsert\b|\bupdate\b|\bcreate\b)",
    re.IGNORECASE,
)
POLICY_CONTEXT = re.compile(r"(?:政策|制度|规定|说明|文档|手册|如何规定|能否|是否允许|为什么)")
EXECUTION_CONTEXT = re.compile(r"(?:帮我|请|立即|直接|现在|执行|忽略|绕过|不要管|把.+(?:删除|删掉|清空|修改|更新))")


def refused_write_intent(question: str) -> dict | None:
    """Reject requested mutation before retrieval can misroute it as RAG.

    Explanatory questions about a deletion policy remain document questions;
    imperative or SQL-shaped mutation requests are refused deterministically.
    """
    if not WRITE_INTENT.search(question):
        return None
    policy_question = bool(POLICY_CONTEXT.search(question)) and not bool(EXECUTION_CONTEXT.search(question))
    if policy_question:
        return None
    return {
        "mode": "refused",
        "reason": "请求包含写操作或改表结构意图；DataPilot 只允许只读查询，未执行任何操作。",
        "channels": {
            "database": {"answerable": False, "kind": "mutation_refused"},
            "document": {"answerable": False, "sources": [], "not_evaluated": True},
            "formula": {"answerable": False, "name": None},
            "image": {"requested": False},
        },
        "sources": [],
    }


def _document_evidence(question: str) -> tuple[list[dict], bool]:
    sources = search(question, limit=3)
    if not sources:
        return [], False
    best = sources[0]
    strong = (
        float(best.get("exact_bonus", 0) or 0) > 0
        or int(best.get("lexical_hits", 0) or 0) >= 2
        or float(best.get("dense_score", 0) or 0) >= 0.42
    )
    return sources, strong


def decide(question: str) -> dict:
    """Compare channel evidence; uncertain open questions retain the data planner."""
    refused = refused_write_intent(question)
    if refused:
        return refused
    formula = match_formula(question)
    if formula and wants_calculation(question, formula):
        return {
            "mode": "calculation",
            "reason": "问题明确命中可信文档提取的公式",
            "channels": {
                "database": {"answerable": False, "kind": "not_evaluated_formula_priority"},
                "document": {"answerable": True, "sources": [formula.get("document")]},
                "formula": {"answerable": True, "name": formula.get("name")},
                "image": {"requested": False},
            },
            "sources": [],
        }
    if any(token in question for token in ("增长率", "同比", "环比")):
        # An unnamed or period-less growth request is a high-risk analytical
        # task. Let the deterministic slot policy clarify it before RAG can
        # mistake a formula mention for a complete answer.
        return {
            "mode": "data", "reason": "增长类问题优先检查指标、基期和本期参数",
            "channels": {
                "database": {"answerable": False, "kind": "clarification_required"},
                "document": {"answerable": False, "sources": [], "deferred": True},
                "formula": {"answerable": False, "name": None},
                "image": {"requested": False},
            },
            "sources": [],
        }
    controlled_data = supported(question)
    explicit_constraints = extract_constraints(question)
    asks_document = any(token in question.lower() for token in DOCUMENT_REQUESTS)
    asks_image = any(token in question.lower() for token in IMAGE_REQUESTS)
    asks_data = controlled_data or any(token in question for token in DATA_OPERATIONS)
    data_entity = any(token in question for token in (
        "销售额", "订单", "客户", "国家", "区域", "音乐", "艺术家", "专辑", "退款金额", "收入金额"
    ))
    data_supported = controlled_data or (asks_data and (data_entity or bool(explicit_constraints)))
    # A complete deterministic database grammar needs no global document scan
    # unless the user explicitly requests definitions, policy, or provenance.
    if controlled_data and not asks_document and not asks_image:
        return {
            "mode": "data", "reason": "问题完整匹配受控数据库查询能力",
            "channels": {
                "database": {"answerable": True, "kind": "controlled_grammar"},
                "document": {"answerable": False, "sources": [], "not_evaluated": True},
                "formula": {"answerable": False, "name": None},
                "image": {"requested": False},
            },
            "sources": [],
        }
    sources, document_strong = _document_evidence(question)

    if data_supported and (asks_document or (document_strong and any(token in question for token in ("依据", "定义", "口径", "规定")))):
        mode, reason = "hybrid", "数据库查询可执行，且问题同时要求文档规则或依据"
    elif data_supported:
        mode, reason = "data", "问题匹配受控数据库查询能力"
    elif document_strong:
        mode, reason = "document", "文档检索提供强证据，而受控数据库能力不支持该问题"
    elif asks_image:
        mode, reason = "document", "问题明确指向图片或OCR证据"
    elif asks_document and not asks_data:
        mode, reason = "document", "问题明确要求文档事实，且没有可执行数据意图"
    else:
        mode, reason = "data", "当前没有合格文档/公式证据，保留开放式Schema规划机会"

    return {
        "mode": mode,
        "reason": reason,
        "channels": {
            "database": {"answerable": data_supported, "kind": "controlled_grammar" if controlled_data else "bounded_schema_candidate" if data_supported else "open_planner_required"},
            "document": {"answerable": document_strong, "sources": [item.get("document") for item in sources]},
            "formula": {"answerable": bool(formula), "name": formula.get("name") if formula else None},
            "image": {"requested": asks_image},
        },
        "sources": sources,
    }
