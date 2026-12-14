"""Declarative business-element extraction for explainable question parsing."""

from __future__ import annotations

from dataclasses import dataclass
import re

from .intent_patterns import parse_genre_value
from .query_constraints import extract_constraints


@dataclass(frozen=True)
class ElementRule:
    kind: str
    canonical: str
    pattern: str
    meaning: str


# Adding an element is intentionally data-driven: extend this table rather than
# modifying route or SQL code. It remains a controlled baseline, not open IE.
RULES = (
    ElementRule("metric", "net_sales", r"(?:净)?销售额|营业额|营收", "订单金额减去已确认退款"),
    ElementRule("metric", "refund", r"退款(?:金额)?", "已确认退款金额"),
    ElementRule("metric", "customer_count", r"客户(?:数量|有多少)", "客户记录数量"),
    ElementRule("metric", "order_count", r"订单(?:数量|有多少)|多少(?:张)?订单", "订单记录数量"),
    ElementRule("metric", "average_order", r"平均订单金额|客单价", "订单总额平均值"),
    ElementRule("metric", "sales_volume", r"销量", "订单明细购买数量"),
    ElementRule("metric", "customer_spend", r"总消费|消费(?:金额)?|花费|花钱|购买金额|订单金额", "按客户汇总订单金额"),
    ElementRule("dimension", "customer", r"客户|顾客|消费者|用户|听众|购买者", "按客户分组"),
    ElementRule("dimension", "region", r"区域|华东|华南|华北", "客户服务区域"),
    ElementRule("dimension", "country", r"国家", "客户所在国家"),
    ElementRule("dimension", "genre", r"音乐类型", "曲目所属音乐类型"),
    ElementRule("dimension", "artist", r"艺术家", "曲目所属艺术家"),
    ElementRule("dimension", "album", r"专辑", "曲目所属专辑"),
    ElementRule("filter", "region=华东", r"华东", "区域等于华东"),
    ElementRule("filter", "region=华南", r"华南", "区域等于华南"),
    ElementRule("filter", "region=华北", r"华北", "区域等于华北"),
    ElementRule("filter", "country=USA", r"美国", "国家等于美国（USA）"),
    ElementRule("filter", "country=Canada", r"加拿大", "国家等于加拿大（Canada）"),
    ElementRule("filter", "country=Brazil", r"巴西", "国家等于巴西（Brazil）"),
    ElementRule("filter", "country=France", r"法国", "国家等于法国（France）"),
    ElementRule("filter", "country=Germany", r"德国", "国家等于德国（Germany）"),
    ElementRule("filter", "country=United Kingdom", r"英国", "国家等于英国（United Kingdom）"),
    ElementRule("time", "year", r"(?P<value>(?:18|19|20|21)\d{2})\s*年?", "统计年份"),
    ElementRule("operation", "ranking", r"排名|最高|最多|最大|最低|最少|最小|第一|首位|末位|最受欢迎", "按指标排序并按要求取值"),
    ElementRule("operation", "aggregate", r"总(?:销售额|收入)|数量|多少|平均|客单价", "聚合统计"),
)


def extract_elements(question: str) -> list[dict[str, str]]:
    elements: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for rule in RULES:
        for match in re.finditer(rule.pattern, question, re.IGNORECASE):
            value = match.groupdict().get("value") or rule.canonical
            identity = (rule.kind, rule.canonical, value)
            if identity in seen:
                continue
            seen.add(identity)
            elements.append({
                "kind": rule.kind,
                "canonical": rule.canonical,
                "value": value,
                "surface": match.group(0),
                "meaning": rule.meaning,
            })
    genre = parse_genre_value(question)
    if genre and not any(item["canonical"] == f"genre={genre[0]}" for item in elements):
        elements.append({
            "kind": "filter", "canonical": f"genre={genre[0]}",
            "value": f"genre={genre[0]}", "surface": genre[1],
            "meaning": f"音乐类型等于 {genre[0]}",
        })
    existing_filters = {item["canonical"] for item in elements if item["kind"] == "filter"}
    for constraint in extract_constraints(question):
        if constraint["slot"] == "time" and any(
            item["kind"] == "time" and str(item["value"]) == str(constraint["value"])
            for item in elements
        ):
            continue
        canonical = f'{constraint["slot"]}={constraint["value"]}'
        if canonical in existing_filters or constraint["slot"] == "genre" and any(
            item["canonical"] == f'genre={constraint["value"]}' for item in elements
        ):
            continue
        elements.append({
            "kind": "filter", "canonical": canonical, "value": canonical,
            "surface": constraint["surface"],
            "meaning": f'{constraint["field"]} 等于 {constraint["value"]}',
        })
        existing_filters.add(canonical)
    return elements
