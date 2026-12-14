"""Schema-first answerability boundary for requests no source can support."""
from __future__ import annotations

import re

from .schema_catalog import SCHEMA_CATALOG


ATTRIBUTE_CONCEPTS = {
    "salary": {
        "label": "工资/薪资",
        "aliases": ("工资", "薪资", "薪酬", "月薪", "年薪", "收入待遇"),
        "column_aliases": ("salary", "wage", "compensation", "payroll"),
    },
}


def _entity(question: str) -> dict | None:
    candidates = []
    for table in SCHEMA_CATALOG.get("tables", []):
        names = [table.get("meaning", ""), *table.get("aliases", [])]
        hits = [name for name in names if name and name in question]
        if hits:
            candidates.append((max(map(len, hits)), table))
    return max(candidates, key=lambda item: item[0])[1] if candidates else None


def check(question: str) -> dict | None:
    """Return a transparent boundary only when an asked attribute is absent."""
    table = _entity(question)
    if not table:
        return None
    requested = next((concept for concept in ATTRIBUTE_CONCEPTS.values()
                      if any(alias in question for alias in concept["aliases"])), None)
    if not requested:
        return None
    searchable = " ".join(
        str(value).lower()
        for column in table.get("columns", [])
        for value in (column.get("name", ""), column.get("meaning", ""), *column.get("aliases", []))
    )
    if any(alias.lower() in searchable for alias in requested["column_aliases"] + requested["aliases"]):
        return None
    return {
        "answerable": False,
        "table": table["name"],
        "entity": table.get("meaning", table["name"]),
        "attribute": requested["label"],
        "available_fields": [column.get("meaning") or column["name"] for column in table.get("columns", [])],
        "reason": f"{table['name']} 表没有{requested['label']}字段，现有数据库无法据实回答。",
    }
