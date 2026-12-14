"""Controlled Schema retrieval stress test with synthetic distractor tables."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from unittest.mock import patch

from app import schema_retriever, open_nl2sql
from app.schema_catalog import SCHEMA_CATALOG

CASES = [
    ("加拿大客户数量是多少？", ["Customer"]),
    ("客户购买数量按音乐类型排名", ["Customer", "Invoice", "InvoiceLine", "Track", "Genre"]),
    ("艺术家歌曲销量排名", ["Artist", "Album", "Track", "InvoiceLine"]),
    ("专辑销售额排名", ["Album", "Track", "InvoiceLine"]),
    ("华南区域净销售额与退款金额", ["sales_records"]),
    ("订单总金额按客户国家统计", ["Customer", "Invoice"]),
]


def catalog():
    result = deepcopy(SCHEMA_CATALOG)
    for index in range(40):
        topic = ("客户", "订单", "音乐", "退款")[index % 4]
        result["tables"].append({
            "name": f"audit_{index:02d}", "source": "synthetic_distractor", "domain": "administration",
            "meaning": f"{topic}系统操作审计", "aliases": [f"{topic}审计"],
            "description": f"记录{topic}页面权限配置和日志，不包含业务购买金额、客户国家或销售事实",
            "columns": [{"name": "EventId", "type": "INTEGER"},
                        {"name": "Operator", "type": "TEXT", "meaning": "系统操作员"}],
        })
    return result


def main():
    candidate_catalog = catalog()
    rows = []
    with patch.object(schema_retriever, "SCHEMA_CATALOG", candidate_catalog), \
         patch.object(open_nl2sql, "SCHEMA_CATALOG", candidate_catalog), \
         patch.object(schema_retriever, "dense_similarities", return_value=None), \
         patch.object(open_nl2sql, "complete_json", return_value={"action": "unsupported"}):
        for question, expected in CASES:
            semantic = schema_retriever.retrieve(question)
            _, completed = open_nl2sql.generate(question)
            found = {item["table"] for item in completed["candidates"]}
            rows.append({"question": question, "expected_path_tables": expected,
                         "semantic_candidates": [item["table"] for item in semantic["candidates"]],
                         "with_fk_bridges": sorted(found),
                         "missing": sorted(set(expected) - found),
                         "candidate_precision": len(set(expected) & found) / len(found) if found else 0.0,
                         "distractor_count": len([name for name in found if name.startswith("audit_")]),
                         "path_covered": set(expected) <= found})
    report = {"generated_at": datetime.now(timezone.utc).isoformat(),
              "table_count": len(candidate_catalog["tables"]), "distractors": 40,
              "model_calls": 0, "cases": rows,
              "path_coverage": sum(row["path_covered"] for row in rows) / len(rows),
              "mean_candidate_precision": sum(row["candidate_precision"] for row in rows) / len(rows),
              "limitations": ["Synthetic distractors; not an independent real enterprise catalog.",
                              "Checks candidate/path coverage, not SQL generation accuracy.",
                              "Planner response is stubbed so no external model is contacted."]}
    output_dir = Path(os.environ.get(
        "DATAPILOT_TEST_REPORT_DIR",
        Path(__file__).resolve().parent.parent / "outputs",
    ))
    target = output_dir / "schema-evaluation.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    main()
