"""Conservative chart metadata candidates derived from OCR regions."""
from __future__ import annotations

import re


NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)%?$")
TITLE_WORDS = ("趋势", "占比", "分布", "同比", "环比", "排名", "销售", "收入", "数量", "增长")


def _bounds(region: dict) -> tuple[float, float, float, float] | None:
    box = region.get("box") or []
    if len(box) < 4:
        return None
    xs, ys = [float(x) for x, _ in box], [float(y) for _, y in box]
    return min(xs), min(ys), max(xs), max(ys)


def detect(regions: list[dict]) -> list[dict]:
    items = []
    for region in regions:
        bounds = _bounds(region)
        text = str(region.get("text", "")).strip()
        if bounds and text:
            items.append({"text": text, "confidence": float(region.get("confidence", 0)), "bounds": bounds})
    if len(items) < 5:
        return []
    left = min(x["bounds"][0] for x in items); top = min(x["bounds"][1] for x in items)
    right = max(x["bounds"][2] for x in items); bottom = max(x["bounds"][3] for x in items)
    width, height = max(1, right - left), max(1, bottom - top)
    numeric = [x for x in items if NUMBER.fullmatch(x["text"].replace(",", ""))]
    labels = [x for x in items if x not in numeric and len(x["text"]) <= 24]
    # A chart normally has several numeric marks and several categorical labels.
    if len(numeric) < 3 or len(labels) < 2:
        return []
    titles = [x for x in labels if x["bounds"][1] <= top + height * 0.25 and any(word in x["text"] for word in TITLE_WORDS)]
    x_axis = [x["text"] for x in labels if x["bounds"][1] >= top + height * 0.72]
    y_axis = [x["text"] for x in labels if x["bounds"][0] <= left + width * 0.25]
    legend = [x["text"] for x in labels if x["bounds"][0] >= left + width * 0.62 and x["bounds"][1] <= top + height * 0.45]
    return [{
        "chart": 1, "status": "candidate",
        "title": titles[0]["text"] if titles else None,
        "x_axis_labels": list(dict.fromkeys(x_axis))[:20],
        "y_axis_labels": list(dict.fromkeys(y_axis))[:20],
        "legend_candidates": list(dict.fromkeys(legend))[:12],
        "numeric_labels": [x["text"] for x in numeric][:50],
        "confidence": round(sum(x["confidence"] for x in items) / len(items), 4),
        "warning": "仅提取 OCR 可见标注，尚未把数值绑定到柱、线或扇区。",
    }]
