from benchmark_rag_scale import candidates, run_case


def test_scale_corpus_has_one_target_page():
    corpus = candidates(10)
    assert len(corpus) == 10
    assert sum("安全停机流程" in row["content"] for row in corpus) == 1


def test_small_scale_target_is_ranked_first():
    result = run_case(10, repeats=2)
    assert result["target_rank"] == 1
    assert result["target_top1_rate"] == 1
