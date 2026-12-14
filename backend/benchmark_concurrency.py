"""Deterministic local API concurrency benchmark for competition evidence."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import platform
import statistics
import time

from fastapi.testclient import TestClient

from app.main import app


OUTPUT = Path(__file__).resolve().parents[1] / "outputs" / "concurrency-benchmark.json"
QUESTIONS = (
    "客户数量是多少？",
    "美国销售额是多少？",
    "销售额的统计口径是什么？",
)


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


def run_case(client: TestClient, workers: int, requests: int) -> dict:
    def request(index: int) -> float:
        started = time.perf_counter()
        response = client.post("/api/ask", json={"question": QUESTIONS[index % len(QUESTIONS)]})
        response.raise_for_status()
        return (time.perf_counter() - started) * 1000

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as executor:
        latencies = list(executor.map(request, range(requests)))
    wall_seconds = time.perf_counter() - started
    return {
        "workers": workers,
        "requests": requests,
        "successful": len(latencies),
        "throughput_requests_per_second": round(requests / wall_seconds, 2),
        "latency_ms_mean": round(statistics.fmean(latencies), 2),
        "latency_ms_p95": round(percentile(latencies, 0.95), 2),
        "latency_ms_max": round(max(latencies), 2),
    }


def generate(requests_per_case: int = 60) -> dict:
    with TestClient(app) as client:
        client.get("/health").raise_for_status()
        results = [run_case(client, workers, requests_per_case) for workers in (1, 4, 8)]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": "in-process FastAPI TestClient; includes routing, database/RAG and response serialization; excludes browser and network",
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "logical_cpu_count": os.cpu_count(),
        },
        "workload": list(QUESTIONS),
        "results": results,
        "interpretation": "Local engineering baseline, not a production load-test capacity guarantee.",
    }


if __name__ == "__main__":
    report = generate()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
