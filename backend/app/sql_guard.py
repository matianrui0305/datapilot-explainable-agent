"""SQL execution guard for the controlled NL2SQL path.

V0.1 produces SQL from fixed templates. This guard makes that trust boundary
explicit, so a later LLM-based planner cannot execute arbitrary statements.
"""
import re

ALLOWED_TABLES = {
    "sales_records", "customer", "invoice", "invoiceline", "track",
    "genre", "album", "artist", "employee", "mediatype", "playlist", "playlisttrack",
}
FORBIDDEN_KEYWORDS = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|attach|pragma)\b",
    re.IGNORECASE,
)
TABLE_REFERENCE = re.compile(r'\b(?:from|join)\s+[\[\"]?([a-zA-Z_][\w]*)[\]\"]?', re.IGNORECASE)
EXTRACT_FUNCTION = re.compile(r'\bextract\s*\(\s*[a-z_]+\s+from\s+[a-zA-Z_][\w.\"]*\s*\)', re.IGNORECASE)
SINGLE_QUOTED_VALUE = re.compile(r"'(?:''|[^'])*'")


class UnsafeSqlError(ValueError):
    pass


def validate_readonly_sql(sql: str) -> None:
    normalized = " ".join(sql.strip().split())
    if not normalized.lower().startswith("select "):
        raise UnsafeSqlError("只允许执行查询语句。")
    if ";" in normalized or "--" in normalized or "/*" in normalized:
        raise UnsafeSqlError("不允许多语句或 SQL 注释。")
    if FORBIDDEN_KEYWORDS.search(normalized):
        raise UnsafeSqlError("查询包含不允许的操作。")
    # FROM inside EXTRACT(YEAR FROM column) and inside string values is not a
    # table reference. Remove only these tightly-defined constructs before
    # collecting the real FROM/JOIN targets; the original SQL is still checked
    # for forbidden operations above.
    table_scan = SINGLE_QUOTED_VALUE.sub("''", normalized)
    table_scan = EXTRACT_FUNCTION.sub("EXTRACT_VALUE", table_scan)
    tables = {name.lower() for name in TABLE_REFERENCE.findall(table_scan)}
    if not tables or not tables.issubset(ALLOWED_TABLES):
        raise UnsafeSqlError("查询引用了未授权的数据表。")
