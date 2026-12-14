"""Controlled formula recognition and calculation grounded in business docs."""

import re

AMOUNT = re.compile(r"订单金额(?:为|是|：|:)?\s*(\d+(?:\.\d+)?)\s*元?")
REFUND = re.compile(r"(?:已确认)?退款金额(?:为|是|：|:)?\s*(\d+(?:\.\d+)?)\s*元?")


def recognize(question: str) -> dict | None:
    if "净销售额" not in question:
        return None
    amount = AMOUNT.search(question)
    refund = REFUND.search(question)
    if not amount or not refund:
        return None
    values = {"订单金额": float(amount.group(1)), "已确认退款金额": float(refund.group(1))}
    result = values["订单金额"] - values["已确认退款金额"]
    return {
        "name": "净销售额", "formula": "净销售额 = 订单金额 - 已确认退款金额",
        "inputs": values, "expression": f"{values['订单金额']:.2f} - {values['已确认退款金额']:.2f}",
        "result": round(result, 2), "unit": "人民币元", "document": "metric_definition.md",
    }
