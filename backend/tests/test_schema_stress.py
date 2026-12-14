from evaluate_schema import main


def test_synthetic_schema_path_coverage_and_noise_are_reported():
    report = main()
    assert report['table_count'] >= 40
    assert report['model_calls'] == 0
    assert report['path_coverage'] == 1.0
    assert 0 < report['mean_candidate_precision'] <= 1
    # Noise injection must be reported even when the retriever correctly
    # prunes every distractor from all case-level candidate sets.
    assert report['distractors'] >= 40
    assert all(row['distractor_count'] >= 0 for row in report['cases'])
    assert report['limitations']
