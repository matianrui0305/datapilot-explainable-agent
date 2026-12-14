"""Extract and enforce explicit user constraints before SQL execution.

This module is deliberately independent from the LLM.  Values come from the
Schema Catalog or the bundled database, so a planner may interpret the query
but may not silently discard a condition the user actually stated.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re
import sqlite3

from .intent_patterns import parse_genre_value
from .schema_catalog import SCHEMA_CATALOG


DB = Path(__file__).resolve().parent.parent / "data" / "chinook-official.db"


def _norm(value) -> str:
    return re.sub(r"\s+", " ", str(value).strip()).casefold()


@lru_cache(maxsize=1)
def _dimension_values() -> dict[str, tuple[str, ...]]:
    if not DB.exists():
        return {}
    queries = {
        "Artist.Name": 'SELECT DISTINCT "Name" FROM "Artist" WHERE "Name" IS NOT NULL',
        "Album.Title": 'SELECT DISTINCT "Title" FROM "Album" WHERE "Title" IS NOT NULL',
        "Track.Name": 'SELECT DISTINCT "Name" FROM "Track" WHERE "Name" IS NOT NULL',
        "MediaType.Name": 'SELECT DISTINCT "Name" FROM "MediaType" WHERE "Name" IS NOT NULL',
        "Playlist.Name": 'SELECT DISTINCT "Name" FROM "Playlist" WHERE "Name" IS NOT NULL',
        "Customer.Country": 'SELECT DISTINCT "Country" FROM "Customer" WHERE "Country" IS NOT NULL',
    }
    with sqlite3.connect(DB) as connection:
        return {
            field: tuple(row[0] for row in connection.execute(sql).fetchall() if row[0])
            for field, sql in queries.items()
        }


def _mentions(folded: str, value: str) -> bool:
    """判断 value 是否作为**独立词**出现在问题里。

    直接子串匹配会误伤：Track 表里有 "Slave"、"Powerslave"，
    问「Audioslave 的销量」时 "Slave" 会命中文中片段，
    凭空多出一个 Track.Name 约束，导致整条问句被判"条件未进入计划"。
    拉丁字母要求前后不是字母/数字；中文没有词边界，仍用子串。

    注意：**不要在这里用正则**。这个函数会对 600+ 个实体值各调用一次，
    每次 `re.compile` 会让单次请求从 0ms 涨到 200ms 量级。
    纯 str.find + 相邻字符判断是微秒级，效果等价。
    """
    needle = value.casefold().strip()
    if not needle:
        return False
    if not needle.isascii():
        return needle in folded
    width = len(needle)
    start = folded.find(needle)
    while start != -1:
        end = start + width
        before = folded[start - 1] if start > 0 else ""
        after = folded[end] if end < len(folded) else ""
        if not (before.isascii() and before.isalnum()) and not (after.isascii() and after.isalnum()):
            return True
        start = folded.find(needle, start + 1)
    return False


def _append(items: list[dict], seen: set[tuple], *, slot: str, field: str,
            value, surface: str, source: str, alternate_fields: tuple[str, ...] = ()) -> None:
    identity = (slot, field, _norm(value))
    if identity in seen:
        return
    seen.add(identity)
    items.append({
        "slot": slot, "field": field, "value": value, "surface": surface,
        "source": source, "alternate_fields": list(alternate_fields),
    })


def extract_constraints(question: str) -> list[dict]:
    """Return every explicit, catalog-backed filter stated by the user."""
    items: list[dict] = []
    seen: set[tuple] = set()
    folded = question.casefold()

    for match in re.finditer(r"(?<!\d)(20\d{2})\s*年?", question):
        _append(items, seen, slot="time", field="Invoice.InvoiceDate",
                value=match.group(1), surface=match.group(0), source="typed_pattern",
                alternate_fields=("sales_records.order_date",))

    for region in ("华东", "华南", "华北"):
        if region in question:
            _append(items, seen, slot="region", field="sales_records.region",
                    value=region, surface=region, source="schema_value_alias")

    customer = next(table for table in SCHEMA_CATALOG["tables"] if table["name"] == "Customer")
    country_column = next(column for column in customer["columns"] if column["name"] == "Country")
    aliases = dict(country_column.get("value_aliases", {}))
    for value in _dimension_values().get("Customer.Country", ()):
        aliases.setdefault(value, value)
    for surface, value in sorted(aliases.items(), key=lambda pair: len(pair[0]), reverse=True):
        if _mentions(folded, surface):
            _append(items, seen, slot="country", field="Customer.Country",
                    value=value, surface=surface, source="schema_value_catalog",
                    alternate_fields=("Invoice.BillingCountry",))

    genre = parse_genre_value(question)
    if genre:
        _append(items, seen, slot="genre", field="Genre.Name",
                value=genre[0], surface=genre[1], source="schema_value_catalog")

    # Longest matches win within each field. Values are read from the bundled
    # official database rather than invented by the model.
    for field, values in _dimension_values().items():
        if field == "Customer.Country":
            continue
        matches = [(value, question.lower().find(value.lower())) for value in values
                   if len(value.strip()) >= 3 and _mentions(folded, value)]
        if not matches:
            continue
        for value, _ in sorted(matches, key=lambda item: len(item[0]), reverse=True):
            _append(items, seen, slot=field.split(".", 1)[0].lower(), field=field,
                    value=value, surface=value, source="database_dimension_dictionary")
            # Avoid a shorter nested title/name becoming a second accidental
            # constraint for the same dimension.
            break

    # 同一串名字可能同时出现在艺术家表、专辑表、曲目表里：
    #   "Iron Maiden" 既是艺术家也是专辑名（库里有 12 位）；
    #   "Minha Historia" 既是专辑名也是曲目名。
    # 这时会生成多个约束，而查询计划只会绑定其中一个，
    # 校验必然判失败、整条问句被 422 拒绝。
    # 处理：同一个值只保留一个约束，其余字段作为 alternate_fields 备选。
    _MERGE_SLOTS = {"artist", "album", "track"}
    merged: dict[str, dict] = {}
    for item in items:
        if item["slot"] not in _MERGE_SLOTS:
            continue
        key = item["value"].casefold()
        kept = merged.get(key)
        if kept is None:
            merged[key] = item
            continue
        alternates = set(kept.get("alternate_fields", ()))
        alternates.add(item["field"])
        kept["alternate_fields"] = tuple(sorted(alternates))
    if merged:
        items = [item for item in items
                 if item["slot"] not in _MERGE_SLOTS
                 or merged.get(item["value"].casefold()) is item]
    return items


def validate_constraint_binding(constraints: list[dict], sql: str, params: dict, *, strict_fields: bool = False) -> list[dict]:
    """Prove that each explicit constraint reaches both SQL and bound params."""
    normalized_params = [_norm(value) for value in params.values()]
    normalized_sql = sql.casefold().replace('"', '')
    referenced_tables = set(re.findall(r"\b(?:from|join)\s+([a-z_]\w*)", normalized_sql))
    checks: list[dict] = []
    missing: list[str] = []
    for item in constraints:
        value_bound = _norm(item["value"]) in normalized_params
        candidate_fields = [item["field"], *item.get("alternate_fields", [])]
        def field_is_bound(field: str) -> bool:
            normalized_field = field.casefold().replace('"', '')
            table, column = normalized_field.rsplit('.', 1)
            if normalized_field in normalized_sql:
                return True
            column_present = re.search(rf"\b{re.escape(column)}\b", normalized_sql) is not None
            if not strict_fields:
                return column_present
            # An unqualified column is unambiguous only when its declared table
            # is actually part of the query. This still rejects Artist.Name
            # accidentally being applied to Genre.Name.
            return table in referenced_tables and column_present
        field_bound = any(field_is_bound(field) for field in candidate_fields)
        passed = value_bound and field_bound
        detail = f'{item["surface"]} → {item["field"]} = {item["value"]}'
        checks.append({"name": f'explicit_{item["slot"]}_binding',
                       "status": "passed" if passed else "failed", "detail": detail})
        if not passed:
            missing.append(detail)
    if missing:
        raise ValueError("显式条件未进入查询计划：" + "；".join(missing))
    return checks
