"""Conservative OCR-box table candidate reconstruction.

This recovers row/cell structure for visually aligned text.  It deliberately
labels results as candidates: merged cells, borderless financial statements and
charts still require a dedicated layout model.
"""
from __future__ import annotations

from statistics import median
from math import isfinite


def _geometry(region: dict) -> dict | None:
    box = region.get("box") or []
    if len(box) < 4:
        return None
    try:
        xs = [float(point[0]) for point in box]
        ys = [float(point[1]) for point in box]
        confidence = float(region.get("confidence", 0))
    except (TypeError, ValueError, IndexError):
        return None
    if not all(isfinite(value) for value in [*xs, *ys, confidence]):
        return None
    if min(xs) < 0 or min(ys) < 0 or max(xs) <= min(xs) or max(ys) <= min(ys):
        return None
    return {
        "text": str(region.get("text", "")).strip(),
        "confidence": min(1.0, max(0.0, confidence)),
        "left": min(xs), "right": max(xs), "top": min(ys), "bottom": max(ys),
        "center_y": (min(ys) + max(ys)) / 2,
        "height": max(1.0, max(ys) - min(ys)),
    }


def detect(regions: list[dict]) -> list[dict]:
    cells = [cell for item in regions if (cell := _geometry(item)) and cell["text"]]
    if len(cells) < 4:
        return []
    typical_height = median(cell["height"] for cell in cells)
    tolerance = max(4.0, typical_height * 0.65)
    rows: list[list[dict]] = []
    for cell in sorted(cells, key=lambda item: (item["center_y"], item["left"])):
        target = next((row for row in reversed(rows) if abs(median(x["center_y"] for x in row) - cell["center_y"]) <= tolerance), None)
        if target is None:
            rows.append([cell])
        else:
            target.append(cell)

    aligned = [sorted(row, key=lambda item: item["left"]) for row in rows if len(row) >= 2]
    groups: list[list[list[dict]]] = []
    for row in aligned:
        if not groups:
            groups.append([row])
            continue
        previous_bottom = max(cell["bottom"] for cell in groups[-1][-1])
        current_top = min(cell["top"] for cell in row)
        if current_top - previous_bottom <= typical_height * 2.5:
            groups[-1].append(row)
        else:
            groups.append([row])

    tables = []
    for group in groups:
        if len(group) < 2:
            continue
        counts = [len(row) for row in group]
        dominant = max(set(counts), key=counts.count)
        if sum(count == dominant for count in counts) / len(counts) < 0.6:
            continue
        tables.append({
            "table": len(tables) + 1,
            "row_count": len(group),
            "column_count": dominant,
            "confidence": round(sum(cell["confidence"] for row in group for cell in row) / sum(len(row) for row in group), 4),
            "rows": [[cell["text"] for cell in row] for row in group],
            "cells": [[{
                "text": cell["text"],
                "row": row_index + 1, "column": column_index + 1,
                "bbox": [round(cell[key], 1) for key in ("left", "top", "right", "bottom")],
                "confidence": round(cell["confidence"], 4),
                "status": "candidate",
            } for column_index, cell in enumerate(row)] for row_index, row in enumerate(group)],
            "bbox": [
                round(min(cell["left"] for row in group for cell in row), 1),
                round(min(cell["top"] for row in group for cell in row), 1),
                round(max(cell["right"] for row in group for cell in row), 1),
                round(max(cell["bottom"] for row in group for cell in row), 1),
            ],
            "status": "candidate",
        })
    return tables
