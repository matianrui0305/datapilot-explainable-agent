"""Isolated tabular uploads and a bounded Chinook dimension-enrichment query."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import threading
import zipfile
from contextlib import closing
from pathlib import Path
from xml.etree import ElementTree

from .chinook import DB as CHINOOK_DB, init_chinook


MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 50_000
MAX_COLUMNS = 100
ROOT = Path(os.getenv(
    "DATAPILOT_DATASET_DIR",
    str(Path(__file__).resolve().parent.parent / "data" / "user" / "datasets"),
))
REGISTRY = ROOT / "registry.json"
LOCK = threading.Lock()
IDENTIFIER = re.compile(r"^[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff]{0,63}$")


class DatasetImportError(ValueError):
    pass


def _read_registry() -> list[dict]:
    if not REGISTRY.exists():
        return []
    try:
        value = json.loads(REGISTRY.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return value if isinstance(value, list) else []


def _write_registry(items: list[dict]) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    temporary = REGISTRY.with_suffix(".tmp")
    temporary.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(REGISTRY)


def list_datasets() -> list[dict]:
    with LOCK:
        return _read_registry()


def get_dataset(dataset_id: str) -> dict:
    item = next((item for item in list_datasets() if item.get("id") == dataset_id), None)
    if item is None:
        raise DatasetImportError("上传数据源不存在或已删除。")
    path = (ROOT / item["db_file"]).resolve()
    if not path.is_relative_to(ROOT.resolve()) or not path.is_file():
        raise DatasetImportError("上传数据源文件缺失。")
    return {**item, "db_path": str(path)}


def _xlsx_rows(content: bytes) -> list[list[str]]:
    """Read the first XLSX sheet with the standard library only."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = ["".join(node.text or "" for node in item.iter() if node.tag.endswith("}t"))
                      for item in root if item.tag.endswith("}si")]
        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        relationships = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        relation_targets = {item.attrib.get("Id"): item.attrib.get("Target") for item in relationships}
        first_sheet = next(node for node in workbook.iter() if node.tag.endswith("}sheet"))
        rel_id = next(value for key, value in first_sheet.attrib.items() if key.endswith("}id"))
        target = relation_targets[rel_id].replace("\\", "/")
        sheet_path = target.lstrip("/") if target.startswith("/xl/") else "xl/" + target.lstrip("/")
        sheet = ElementTree.fromstring(archive.read(sheet_path))
    except (KeyError, StopIteration, zipfile.BadZipFile, ElementTree.ParseError) as exc:
        raise DatasetImportError("XLSX 结构无效或没有可读取的工作表。") from exc
    rows = []
    for row in (node for node in sheet.iter() if node.tag.endswith("}row")):
        values = []
        for cell in (node for node in row if node.tag.endswith("}c")):
            value_node = next((node for node in cell if node.tag.endswith("}v")), None)
            value = "" if value_node is None else (value_node.text or "")
            if cell.attrib.get("t") == "s" and value:
                try:
                    value = shared[int(value)]
                except (ValueError, IndexError):
                    value = ""
            values.append(value)
        rows.append(values)
    return rows


def _parse(filename: str, content: bytes) -> tuple[list[str], list[list]]:
    extension = Path(filename).suffix.lower()
    if extension == ".csv":
        try:
            rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
        except UnicodeDecodeError as exc:
            raise DatasetImportError("CSV 必须使用 UTF-8 编码。") from exc
    elif extension == ".json":
        try:
            payload = json.loads(content.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DatasetImportError("JSON 必须是 UTF-8 编码的对象数组。") from exc
        if not isinstance(payload, list) or not payload or any(not isinstance(item, dict) for item in payload):
            raise DatasetImportError("JSON 必须是非空对象数组。")
        headers = list(dict.fromkeys(key for item in payload for key in item))
        if any(any(isinstance(value, (dict, list)) for value in item.values()) for item in payload):
            raise DatasetImportError("JSON 表格的单元格只能是字符串、数字、布尔值或空值。")
        return headers, [[item.get(key) for key in headers] for item in payload]
    elif extension == ".xlsx":
        rows = _xlsx_rows(content)
    else:
        raise DatasetImportError("数据文件仅支持 CSV、JSON 和 XLSX。")
    if not rows:
        raise DatasetImportError("数据文件为空。")
    return [str(value).strip() for value in rows[0]], rows[1:]


def _infer(values: list) -> str:
    present = [value for value in values if value not in (None, "")]
    if present and all(re.fullmatch(r"[-+]?\d+", str(value).strip()) for value in present):
        return "INTEGER"
    if present:
        try:
            for value in present:
                float(str(value).strip())
            return "REAL"
        except ValueError:
            pass
    return "TEXT"


def import_dataset(filename: str, content: bytes, table_name: str | None = None) -> dict:
    if not content or len(content) > MAX_BYTES:
        raise DatasetImportError("数据文件必须大于0字节且不超过10 MB。")
    headers, rows = _parse(filename, content)
    if not headers or len(headers) > MAX_COLUMNS or len(rows) > MAX_ROWS:
        raise DatasetImportError("数据文件最多100列、50000行。")
    if len(set(headers)) != len(headers) or any(not IDENTIFIER.fullmatch(name) for name in headers):
        raise DatasetImportError("列名必须唯一，且只能包含中英文、数字和下划线，不能以数字开头。")
    normalized_rows = [(list(row) + [None] * len(headers))[:len(headers)] for row in rows]
    rows = [row for row in normalized_rows if any(value not in (None, "") for value in row)]
    if not rows:
        raise DatasetImportError("数据文件没有有效数据行。")
    stem = table_name or Path(filename).stem
    stem = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff]", "_", stem).strip("_")[:40] or "data"
    if not IDENTIFIER.fullmatch(stem):
        stem = "data"
    digest = hashlib.sha256(content).hexdigest()
    dataset_id = digest[:24]
    physical_table = f"up_{dataset_id[:12]}_{stem}"
    types = [_infer([row[index] for row in rows]) for index in range(len(headers))]
    db_file = f"{dataset_id}.db"
    ROOT.mkdir(parents=True, exist_ok=True)
    db_path = ROOT / db_file
    staging = ROOT / f"{dataset_id}.staging.db"
    if staging.exists():
        staging.unlink()
    quoted_columns = ", ".join(f'"{name}" {kind}' for name, kind in zip(headers, types))
    placeholders = ", ".join("?" for _ in headers)
    with closing(sqlite3.connect(staging)) as connection:
        with connection:
            connection.execute(f'CREATE TABLE "{physical_table}" ({quoted_columns})')
            connection.executemany(f'INSERT INTO "{physical_table}" VALUES ({placeholders})', rows)
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise DatasetImportError("上传数据源完整性检查失败。")
    staging.replace(db_path)
    item = {
        "id": dataset_id, "filename": Path(filename).name, "sha256": digest,
        "db_file": db_file, "table": physical_table, "display_table": stem,
        "rows": len(rows), "columns": [
            {"name": name, "type": kind, "sample_values": list(dict.fromkeys(str(row[index]) for row in rows[:20]))[:5]}
            for index, (name, kind) in enumerate(zip(headers, types))
        ],
        "isolation": "independent_sqlite_query_only_attach",
    }
    # 导入本身保持宽松（允许存任意表，联动时才校验），但要把"能不能联动"提前告诉调用方，
    # 否则用户要到提问环节才发现缺列。这里不改导入结果，只附带一个提示字段。
    has_country = any(re.search(r"country|国家", name, re.I) for name in headers)
    has_region = any(re.search(r"region|大区|区域|分区", name, re.I) for name in headers)
    item["linkage_ready"] = bool(has_country and has_region)
    if not item["linkage_ready"]:
        item["linkage_hint"] = "当前联动版需要上传表包含“国家/Country”和“大区/Region”两列，否则只能存储、不能用于问答联动。"
    with LOCK:
        items = [record for record in _read_registry() if record.get("id") != dataset_id]
        items.append(item)
        _write_registry(items)
    return item


def delete_dataset(dataset_id: str) -> dict:
    with LOCK:
        items = _read_registry()
        item = next((item for item in items if item.get("id") == dataset_id), None)
        if item is None:
            raise DatasetImportError("上传数据源不存在或已删除。")
        path = (ROOT / item["db_file"]).resolve()
        if not path.is_relative_to(ROOT.resolve()):
            raise DatasetImportError("拒绝删除数据目录之外的文件。")
        if path.exists():
            path.unlink()
        _write_registry([record for record in items if record.get("id") != dataset_id])
    return {"id": dataset_id, "deleted": True}


def _mapping_columns(item: dict) -> tuple[str, str]:
    names = [column["name"] for column in item["columns"]]
    country = next((name for name in names if re.search(r"country|国家", name, re.I)), None)
    group = next((name for name in names if re.search(r"region|大区|区域|分区", name, re.I)), None)
    if not country or not group or country == group:
        raise DatasetImportError("当前联动版需要上传表包含“国家/Country”和“大区/Region”两列。")
    return country, group


def query_with_chinook(dataset_id: str, question: str) -> dict:
    item = get_dataset(dataset_id)
    country, group = _mapping_columns(item)
    init_chinook()
    with closing(sqlite3.connect(CHINOOK_DB)) as connection:
        connection.row_factory = sqlite3.Row
        # This Windows SQLite build does not enable URI filenames for ATTACH.
        # Attach the already isolated file, then make the entire short-lived
        # connection query-only and deny mutation opcodes at the engine API.
        connection.execute("ATTACH DATABASE ? AS user_data", (item["db_path"],))
        connection.execute("PRAGMA query_only = ON")
        denied = {
            sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
            sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_DROP_TABLE,
            sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_CREATE_INDEX,
            sqlite3.SQLITE_DROP_INDEX,
        }
        connection.set_authorizer(
            lambda action, _arg1, _arg2, _db, _trigger:
            sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK
        )
        values = [row[0] for row in connection.execute(
            f'SELECT DISTINCT "{group}" FROM user_data."{item["table"]}" WHERE "{group}" IS NOT NULL LIMIT 100'
        )]
        selected = next((str(value) for value in values if str(value) and str(value) in question), None)
        where = f' WHERE mapping."{group}" = :group_value' if selected else ""
        sql = (
            f'SELECT mapping."{group}" AS region, ROUND(SUM(Invoice.Total), 2) AS sales_revenue, '
            f'COUNT(DISTINCT Customer.CustomerId) AS customer_count '
            f'FROM Customer JOIN Invoice ON Customer.CustomerId = Invoice.CustomerId '
            f'JOIN user_data."{item["table"]}" AS mapping ON Customer.Country = mapping."{country}"'
            f'{where} GROUP BY mapping."{group}" ORDER BY sales_revenue DESC'
        )
        params = {"group_value": selected} if selected else {}
        rows = [dict(row) for row in connection.execute(sql, params)]
    if not rows:
        answer = "上传数据源与 Chinook 联动后没有找到匹配记录。"
    elif selected and len(rows) == 1:
        answer = f"{selected}销售额为 {rows[0]['sales_revenue']}，客户数为 {rows[0]['customer_count']}。"
    else:
        answer = "各上传分组销售额排名：" + "；".join(
            f"{row['region']} {row['sales_revenue']}" for row in rows
        ) + "。"
    return {
        "answer": answer, "sql": sql, "params": params, "rows": rows,
        "data_source": f"官方 Chinook 1.4.5 + 上传数据 {item['filename']}",
        "dataset": {key: item[key] for key in ("id", "filename", "sha256", "table", "rows", "columns", "isolation")},
        "sql_validation": {"status": "passed", "read_only": True, "attached_mode": "query_only+authorizer", "program_generated": True},
    }
