"""Reproducible SQLite aggregation scale benchmark for the competition report."""

from __future__ import annotations

import json
import sqlite3
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path


SIZES = (1_000, 10_000, 100_000)
REPEATS = 15
OUTPUT = Path(__file__).resolve().parent.parent / "outputs" / "scale-benchmark.json"
QUERY = "SELECT region, ROUND(SUM(amount - refunded), 2) FROM sales_records WHERE order_year = ? GROUP BY region ORDER BY 2 DESC"


def run(size: int) -> dict:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE sales_records (id INTEGER PRIMARY KEY, region TEXT NOT NULL, order_year INTEGER NOT NULL, amount REAL NOT NULL, refunded REAL NOT NULL)"
    )
    regions = ("华东", "华南", "华北")
    rows = ((index, regions[index % 3], 2024 if index % 5 else 2023, 100 + index % 900, index % 17) for index in range(1, size + 1))
    load_started = time.perf_counter()
    connection.executemany("INSERT INTO sales_records VALUES (?, ?, ?, ?, ?)", rows)
    connection.commit()
    load_ms = (time.perf_counter() - load_started) * 1000
    connection.execute("CREATE INDEX idx_sales_year_region ON sales_records(order_year, region)")
    samples = []
    for _ in range(REPEATS):
        started = time.perf_counter()
        result = connection.execute(QUERY, (2024,)).fetchall()
        samples.append((time.perf_counter() - started) * 1000)
    connection.close()
    ordered = sorted(samples)
    return {
        "rows": size,
        "load_ms": round(load_ms, 2),
        "query_repeats": REPEATS,
        "query_result_rows": len(result),
        "latency_ms_mean": round(statistics.mean(samples), 3),
        "latency_ms_p95": round(ordered[int(0.95 * (len(ordered) - 1))], 3),
        "latency_ms_max": round(max(samples), 3),
    }


def main() -> None:
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": "SQLite structured aggregation only; excludes HTTP, RAG and model inference",
        "query": QUERY,
        "results": [run(size) for size in SIZES],
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
