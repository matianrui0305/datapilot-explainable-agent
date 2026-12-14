"""Carry bounded entity values from executed SQL into document retrieval."""
from __future__ import annotations

import re


def qualified_sources(sources: list[dict], context: dict, contracts: list[dict]) -> list[dict]:
    """Require a result entity or an explicitly matched metric source.

    General words such as customer/purchase are too weak to justify attaching
    a document to a database answer. Missing evidence is an acceptable result.
    """
    names = {item.get('document') for item in contracts}
    anchors = [item['value'].casefold() for item in context.get('entities', [])]
    qualified = []
    for source in sources:
        text = source.get('snippet', '').casefold()
        if source.get('document') in names or any(
            re.search(r'(?<!\w)' + re.escape(anchor) + r'(?!\w)', text)
            if re.fullmatch(r'[a-z0-9 ._-]+', anchor) else anchor in text
            for anchor in anchors
        ):
            qualified.append(source)
    return qualified


def retrieval_context(question: str, rows: list[dict], max_entities: int = 8) -> dict:
    entities = []
    for row in rows[:5]:
        for field, value in row.items():
            if not isinstance(value, str):
                continue
            text = re.sub(r"\s+", " ", value).strip()
            # Numbers/dates and long free-form text are not entity anchors.
            if not text or len(text) > 80 or not re.search(r"[A-Za-z\u4e00-\u9fff]", text):
                continue
            if any(item["value"] == text for item in entities):
                continue
            entities.append({"field": field, "value": text})
            if len(entities) >= max_entities:
                break
        if len(entities) >= max_entities:
            break
    suffix = " ".join(item["value"] for item in entities)
    return {"query": (question + " " + suffix).strip(), "entities": entities,
            "method": "executed SQL string values appended as bounded retrieval anchors"}
