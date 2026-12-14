from evaluate import summary


def test_mrr_penalizes_missing_retrievals():
    rows = [
        {"passed": True, "latency_ms": 1, "top3_hit": True, "expected_rank": 1},
        {"passed": False, "latency_ms": 2, "top3_hit": True, "expected_rank": 2},
        {"passed": False, "latency_ms": 3, "top3_hit": False, "expected_rank": None},
    ]
    result = summary(rows)
    assert result["mean_reciprocal_rank"] == 0.5
    assert result["top3_accuracy"] == 0.6667
