from evaluate_open_model import equivalent


def test_oracle_comparison_requires_values_shape_and_order():
    assert equivalent([[3.00000001, 'Canada']], [[3, 'Canada']])
    assert not equivalent([[float('nan')]], [[1]])
    assert not equivalent([[float('inf')]], [[1]])
    assert not equivalent([[1], [2]], [[2], [1]])
    assert not equivalent([[1, 2]], [[1]])
    assert not equivalent([], [[0]])
