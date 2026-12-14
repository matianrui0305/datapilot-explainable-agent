"""Reproducible document retrieval scale benchmark for 10/100/500 pages."""

from __future__ import annotations

import json
import math
import os
import platform
import statistics
import time
import tracemalloc
from datetime import datetime, timezone
from pathlib import Path

from app.rag import _rank


OUTPUT = Path(__file__).resolve().parent.parent / "outputs" / "rag-scale.json"
QUERY = "设备温度异常时如何启动安全停机流程"


def candidates(size: int) -> list[dict]:
    rows = []
    for index in range(size):
        content = f"设备运行维护手册第 {index + 1} 页。日常巡检包括电源、网络、指示灯和运行日志检查。" * 4
        if index == size // 2:
            content += "设备温度异常时，应立即启动安全停机流程，保存运行日志并通知值班工程师。"
        rows.append({"dataset": "synthetic-scale-benchmark", "document": f"manual-{index + 1}.txt", "page": index + 1, "content": content})
    return rows


def run_case(size: int, repeats: int = 10) -> dict:
    corpus = candidates(size)
    target = f"manual-{size // 2 + 1}.txt"
    latencies = []
    ranks = []
    _rank(QUERY, corpus)  # Separate warm-up from measured samples.
    for _ in range(repeats):
        started = time.perf_counter()
        ranked = _rank(QUERY, corpus)
        latencies.append((time.perf_counter() - started) * 1000)
        ranks.append(next((index for index, row in enumerate(ranked, 1) if row["document"] == target), None))
    # Memory instrumentation changes runtime, so measure it in a separate pass.
    tracemalloc.start()
    try:
        _rank(QUERY, corpus)
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    ordered = sorted(latencies)
    return {
        "pages": size,
        "repeats": repeats,
        "target_rank": ranks[0],
        "target_top1_rate": round(sum(rank == 1 for rank in ranks) / repeats, 4),
        "latency_ms_mean": round(statistics.mean(latencies), 2),
        "latency_ms_max": round(max(latencies), 2),
        "latency_ms_p95": round(ordered[max(0, math.ceil(0.95 * repeats) - 1)], 2),
        "latency_ms_samples": [round(value, 3) for value in latencies],
        "python_allocation_peak_bytes": peak_bytes,
        "corpus_characters": sum(len(row["content"]) for row in corpus),
    }


def main() -> None:
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": "in-memory BM25 ranking over deterministic synthetic Chinese manual pages; excludes file parsing and network time",
        "query": QUERY,
        "environment": {"python": platform.python_version(), "os": platform.platform(),
                        "processor": platform.processor(), "logical_cpus": os.cpu_count()},
        "limitations": ["Synthetic repeated text measures scaling, not unseen-document accuracy.",
                        "Excludes OCR, parsing, HTTP, embedding and LLM generation.",
                        "Python allocation peak excludes native-library memory and corpus construction.",
                        "P95 uses nearest rank; ten samples provide a coarse estimate."],
        "results": [run_case(size) for size in (10, 100, 500)],
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(row["target_top1_rate"] == 1 for row in report["results"]) else 1)


if __name__ == "__main__":
    main()
