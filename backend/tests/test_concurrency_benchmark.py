from fastapi.testclient import TestClient

from app.main import app
from benchmark_concurrency import percentile, run_case


def test_percentile_uses_nearest_rank():
    assert percentile([4, 1, 3, 2], 0.75) == 3


def test_small_concurrency_case_completes_all_requests():
    with TestClient(app) as client:
        result = run_case(client, workers=2, requests=6)
    assert result["successful"] == 6
    assert result["throughput_requests_per_second"] > 0
    assert result["latency_ms_p95"] >= result["latency_ms_mean"]
