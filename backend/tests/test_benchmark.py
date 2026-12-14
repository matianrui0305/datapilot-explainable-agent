from benchmark_scale import SIZES, run


def test_scale_benchmark_returns_three_region_rows():
    assert SIZES == (1_000, 10_000, 100_000)
    result = run(1_000)
    assert result["rows"] == 1_000
    assert result["query_result_rows"] == 3
    assert result["latency_ms_max"] >= 0
