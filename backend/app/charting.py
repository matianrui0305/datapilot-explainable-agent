# -*- coding: utf-8 -*-
"""Chart specification for the answer area.

The backend only decides *whether* a result supports a chart and emits a plain
JSON spec (no pixels, no HTML). The Vue layer renders it with dependency-free
SVG components, so the payload stays auditable and the chart never invents
values the SQL did not return.
"""
from __future__ import annotations

import re

# 只有这些意图的出图语义是明确的：时间序列 -> 折线，流向 -> 桑基。
LINE_INTENTS = {"monthly_revenue_series"}
FLOW_INTENTS = {"country_genre_flow", "year_genre_flow"}
SHARE_HINTS = ("占比", "构成", "份额", "比例", "分布")

UNIT_BY_COLUMN = {
    "revenue": "元",
    "total": "元",
    "net_sales": "元",
    "amount": "元",
    "quantity": "首",
    "customer_count": "人",
    "value": "",
    "tracks": "首",
}
UNIT_BY_METRIC = {"revenue": "元", "quantity": "首", "customer_count": "人"}

# 图表上的中文字段名，避免把 SQL 列名直接暴露给用户
COLUMN_LABELS = {
    "month": "月份", "year": "年份", "quarter": "季度",
    "revenue": "销售额", "total": "销售额", "net_sales": "净销售额",
    "quantity": "销量", "customer_count": "客户数",
    "country": "国家", "region": "区域", "genre": "音乐类型",
    "artist": "艺术家", "album": "专辑", "customer": "客户",
}


def _label(column: str) -> str:
    return COLUMN_LABELS.get(column, column)


def _numeric_column(columns: list[str], rows: list[dict]) -> str | None:
    for column in reversed(columns):
        sample = next((row.get(column) for row in rows if row.get(column) not in (None, "")), None)
        if sample is None:
            continue
        try:
            float(sample)
        except (TypeError, ValueError):
            continue
        return column
    return None


def _unit_for(column: str, rows: list[dict], metric: str | None = None) -> str:
    if metric:
        return UNIT_BY_METRIC.get(metric, "")
    if column in UNIT_BY_COLUMN:
        return UNIT_BY_COLUMN[column]
    return ""


def _number(value) -> float:
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return 0.0


# --------------------------------------------------------------------------- sankey
def _sankey(rows: list[dict], source: str, target: str, value: str,
            source_label: str, target_label: str, unit: str,
            top_sources: int = 6, top_targets: int = 7,
            min_share: float = 0.01) -> dict | None:
    flows = []
    for row in rows:
        src, dst = row.get(source), row.get(target)
        if src in (None, "") or dst in (None, ""):
            continue
        amount = _number(row.get(value))
        if amount <= 0:
            continue
        flows.append((str(src), str(dst), amount))
    if len(flows) < 2:
        return None

    total = sum(item[2] for item in flows) or 1.0
    source_totals: dict[str, float] = {}
    target_totals: dict[str, float] = {}
    for src, dst, amount in flows:
        source_totals[src] = source_totals.get(src, 0.0) + amount
        target_totals[dst] = target_totals.get(dst, 0.0) + amount

    kept_sources = {name for name, _ in sorted(source_totals.items(), key=lambda kv: -kv[1])[:top_sources]}
    kept_targets = {name for name, _ in sorted(target_totals.items(), key=lambda kv: -kv[1])[:top_targets]}
    folded_sources = len([name for name in source_totals if name not in kept_sources])
    folded_targets = len([name for name in target_totals if name not in kept_targets])

    def fold(name: str, kept: set[str]) -> str:
        return name if name in kept else "其他"

    links: dict[tuple[str, str], float] = {}
    for src, dst, amount in flows:
        key = (fold(src, kept_sources), fold(dst, kept_targets))
        links[key] = links.get(key, 0.0) + amount

    # 过小的流向会让图变成毛线团，直接丢弃并在 note 里说明。
    threshold = total * min_share
    links = {key: round(amount, 2) for key, amount in links.items() if amount >= threshold}
    if len(links) < 2:
        return None

    def ordered(names: dict[str, float]) -> list[str]:
        head = [name for name, _ in sorted(names.items(), key=lambda kv: -kv[1]) if name != "其他"]
        return head + (["其他"] if "其他" in names else [])

    source_names = ordered({name: source_totals.get(name, 0.0) for name in kept_sources})
    if source_names and all(re.fullmatch(r"\d{4}", name) for name in source_names):
        source_names.sort()  # 年份按时间顺序，而不是按流量大小
    target_names = ordered({name: target_totals.get(name, 0.0) for name in kept_targets})
    # 折叠后可能出现"其他"但原始集合里没有它
    if any(src == "其他" for src, _ in links) and "其他" not in source_names:
        source_names.append("其他")
    if any(dst == "其他" for _, dst in links) and "其他" not in target_names:
        target_names.append("其他")

    def display(name: str, folded: int) -> str:
        return f"其他（{folded}项）" if name == "其他" and folded else name

    nodes = ([{"id": f"s:{name}", "label": display(name, folded_sources), "level": 0} for name in source_names]
             + [{"id": f"t:{name}", "label": display(name, folded_targets), "level": 1} for name in target_names])
    payload_links = [
        {"source": f"s:{src}", "target": f"t:{dst}", "value": amount}
        for (src, dst), amount in sorted(links.items(), key=lambda kv: -kv[1])
    ]
    return {
        "type": "sankey",
        "source_label": source_label,
        "target_label": target_label,
        "unit": unit,
        "nodes": nodes,
        "links": payload_links,
        "note": f"仅显示占总流量 {min_share:.0%} 以上的流向；其余条目归入「其他」。",
    }


# ----------------------------------------------------------------------------- line
def _temporal(values: list[str]) -> bool:
    """折线的横轴必须是时间；国家/流派这类分类轴仍用条形图。"""
    sample = [value for value in values if value][: 5]
    if not sample:
        return False
    return all(re.fullmatch(r"(?:19|20|21)\d{2}(?:[-/]\d{1,2}(?:[-/]\d{1,2})?)?", value.strip())
               for value in sample)


def _line(columns: list[str], rows: list[dict], numeric: str, unit: str) -> dict | None:
    axis = next((column for column in columns if column != numeric), None)
    if axis is None or len(rows) < 3:
        return None
    values = [str(row.get(axis)) for row in rows]
    if not _temporal(values):
        return None
    points = [{"x": str(row.get(axis)), "y": _number(row.get(numeric))} for row in rows]
    return {"type": "line", "axis_label": _label(axis), "value_label": _label(numeric),
            "unit": unit, "points": points}


# ---------------------------------------------------------------------------- donut
def _donut(rows: list[dict], numeric: str, unit: str, columns: list[str], limit: int = 8) -> dict | None:
    label = next((column for column in columns if column != numeric), None)
    if label is None or len(rows) < 2:
        return None
    items = [(str(row.get(label) or "—"), _number(row.get(numeric))) for row in rows]
    items = [item for item in items if item[1] > 0]
    if len(items) < 2:
        return None
    head, tail = items[:limit], items[limit:]
    segments = [{"label": name, "value": value} for name, value in head]
    if tail:
        segments.append({"label": "其他", "value": round(sum(value for _, value in tail), 2)})
    return {"type": "donut", "unit": unit, "segments": segments,
            "note": "占比按本次返回的记录计算。" if not tail else f"仅前 {limit} 项单列，其余合并为「其他」。"}


def build_chart(intent: str, question: str, columns: list[str], rows: list[dict],
                metric: str | None = None) -> dict | None:
    """Return a chart spec, or None when a chart would add noise."""
    if not rows or not columns:
        return None
    numeric = _numeric_column(columns, rows)
    if numeric is None:
        return None
    unit = _unit_for(numeric, rows, metric)

    if intent in FLOW_INTENTS:
        dims = [column for column in columns if column != numeric]
        if len(dims) >= 2:
            labels = {"country": "国家", "genre": "音乐类型", "year": "年份"}
            return _sankey(rows, dims[0], dims[1], numeric,
                           labels.get(dims[0], dims[0]), labels.get(dims[1], dims[1]), unit)

    if intent in LINE_INTENTS or numeric == "revenue" and any(c in columns for c in ("month", "year")) and len(rows) >= 3:
        spec = _line(columns, rows, numeric, unit)
        if spec:
            return spec

    if len(rows) >= 2 and len([c for c in columns if c != numeric]) == 1 and any(
            hint in question for hint in SHARE_HINTS):
        spec = _donut(rows, numeric, unit, columns)
        if spec:
            return spec

    if len(rows) >= 2:
        label = next((c for c in columns if c != numeric), None)
        if label:
            return {"type": "bar", "unit": unit,
                    "rows": [{"label": str(row.get(label) or "—"), "value": _number(row.get(numeric))}
                             for row in rows]}
    return None
