"""Minimal human-in-the-loop terminology registry for the competition MVP."""
from __future__ import annotations

from copy import deepcopy
from threading import Lock
from pathlib import Path
import json
import os
import uuid
import hmac


SEED_TERMS = [
    {"term": "净销额", "target": "net_sales", "meaning": "净销售额", "status": "approved", "source": "business_seed", "ambiguous": False},
    {"term": "流水", "target": None, "meaning": "可能指销售额、交易额或回款额", "status": "clarify", "source": "business_seed", "ambiguous": True},
    {"term": "听众", "target": "Customer", "meaning": "音乐商店语境中的客户或购买者", "status": "approved", "source": "business_seed", "ambiguous": False},
]


class TerminologyRegistry:
    def __init__(self):
        self._path = Path(os.getenv("DATAPILOT_TERMINOLOGY_PATH", Path(__file__).resolve().parent.parent / "data" / "user" / "terminology.json"))
        self._items = {item["term"]: {"id": uuid.uuid4().hex, **item} for item in SEED_TERMS}
        self._lock = Lock()
        if self._path.exists():
            try:
                for item in json.loads(self._path.read_text(encoding="utf-8")):
                    if isinstance(item, dict) and item.get("term"):
                        self._items[item["term"]] = item
            except (OSError, json.JSONDecodeError):
                pass

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(json.dumps(list(self._items.values()), ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self._path)

    def list(self) -> list[dict]:
        with self._lock:
            return deepcopy(list(self._items.values()))

    def suggest(self, term: str, candidates: list[str], context: str, source: str = "user_feedback") -> dict:
        item = {
            "id": uuid.uuid4().hex, "term": term.strip(), "target": None,
            "meaning": " / ".join(candidates), "candidates": candidates,
            "context": context, "status": "pending", "source": source,
            "ambiguous": len(candidates) != 1,
        }
        with self._lock:
            existing = self._items.get(item['term'])
            if existing and existing.get('status') == 'approved':
                return deepcopy(existing)
            self._items[item["term"]] = item
            self._save()
        return deepcopy(item)

    def review(self, item_id: str, decision: str, target: str | None, reviewer: str) -> dict:
        with self._lock:
            item = next((value for value in self._items.values() if value["id"] == item_id), None)
            if not item:
                raise KeyError(item_id)
            item.update({"status": decision, "target": target, "reviewer": reviewer})
            self._save()
            return deepcopy(item)


def admin_token_valid(token: str | None) -> bool:
    expected = os.getenv("DATAPILOT_ADMIN_TOKEN", "").strip()
    return bool(expected) and bool(token) and hmac.compare_digest(token.encode('utf-8'), expected.encode('utf-8'))


terminology = TerminologyRegistry()
