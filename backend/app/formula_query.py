"""Bind natural-language values to formulas extracted from trusted documents."""

from __future__ import annotations

import re

from .document_formula import FormulaError, calculate, catalog


PARAMETER_ALIASES = {
    # 用户嘴里说的"销售额/毛销售额/营业额"其实就是公式里的"订单金额"。
    # 只补别名、不动匹配逻辑（长词优先的排序已经能处理"毛销售额"与"销售额"）。
    "订单金额": ("订单金额", "订单额", "毛销售额", "销售额", "销售金额", "营业额"),
    "已确认退款金额": ("已确认退款金额", "已确认退款", "退款金额", "退款"),
    "收入金额": ("收入金额", "营业收入", "收入"),
    "成本金额": ("成本金额", "营业成本", "成本"),
    "本期收入": ("本期收入", "本期金额", "本期"),
    "基期收入": ("基期收入", "基期金额", "基期"),
}


def _aliases(parameter: str) -> tuple[str, ...]:
    values = PARAMETER_ALIASES.get(parameter, (parameter,))
    # Longest first prevents “退款” from consuming “已确认退款金额”.
    return tuple(sorted(set(values), key=len, reverse=True))


def _value(question: str, parameter: str) -> str | None:
    for alias in _aliases(parameter):
        match = re.search(
            rf"{re.escape(alias)}\s*(?:为|是|=|＝|：|:)?\s*"
            r"(-?\d+(?:\.\d+)?)\s*(?:元|万元|%|％)?",
            question,
            re.IGNORECASE,
        )
        if match:
            return match.group(1)
    return None


def match_formula(question: str) -> dict | None:
    """Return the one explicitly named formula; never guess between formulas."""
    matches = [item for item in catalog() if item["name"] in question]
    if not matches:
        return None
    matches.sort(key=lambda item: len(item["name"]), reverse=True)
    return matches[0]


def wants_calculation(question: str, formula: dict | None = None) -> bool:
    """Separate asking about a formula from asking the system to execute it."""
    formula = formula or match_formula(question)
    if formula is None:
        return False
    bound = sum(_value(question, name) is not None for name in formula["parameters"])
    explicit_action = bool(re.search(r"(?:计算|算出|等于|结果|为多少|是多少)", question))
    conceptual = bool(re.search(r"(?:是否|要不要|什么时候|何时|如何|怎么|为什么|定义|口径|规定|解释)", question))
    return bound > 0 or (explicit_action and not conceptual)


def resolve(question: str) -> dict | None:
    """Resolve a formula query into calculated, clarification, or error state."""
    formula = match_formula(question)
    if formula is None or not wants_calculation(question, formula):
        return None
    inputs = {name: value for name in formula["parameters"] if (value := _value(question, name)) is not None}
    missing = [name for name in formula["parameters"] if name not in inputs]
    if missing:
        return {
            "status": "clarify",
            "formula": formula,
            "inputs": inputs,
            "missing": missing,
            "question": f"要按《{formula['document']}》中的“{formula['name']}”公式计算，还需要：{'、'.join(missing)}。",
        }
    try:
        computed = calculate(formula, inputs)
    except FormulaError as exc:
        return {"status": "error", "formula": formula, "inputs": inputs, "reason": str(exc)}
    unit = "%" if "率" in formula["name"] else ""
    return {"status": "calculated", **computed, "unit": unit}
