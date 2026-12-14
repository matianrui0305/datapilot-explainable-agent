import pytest
from app.open_nl2sql import _validate_query, _bounded_rows
from app.sql_guard import UnsafeSqlError


def plan(sql):
    return {'sql': sql, 'params': {}, 'used_tables': ['Customer'], 'used_fields': []}


@pytest.mark.parametrize('sql', [
    'SELECT CustomerId FROM Customer',
    'SELECT CustomerId FROM Customer LIMIT 10000',
    'SELECT load_extension(CustomerId) FROM Customer LIMIT 1',
    'SELECT randomblob(999999999) FROM Customer LIMIT 1',
    'SELECT COUNT(*) FROM Customer UNION SELECT COUNT(*) FROM Customer',
])
def test_reject_unbounded_or_unsafe_function_query(sql):
    with pytest.raises(UnsafeSqlError):
        _validate_query(plan(sql), {'Customer'})


def test_allow_bounded_detail_and_ordinary_aggregate():
    _validate_query(plan('SELECT CustomerId FROM Customer LIMIT 100'), {'Customer'})
    _validate_query(plan('SELECT COUNT(*) AS value FROM Customer'), {'Customer'})


def test_large_results_are_not_silently_truncated():
    class Result:
        def mappings(self):
            return ({'value': i} for i in range(1000000))
    with pytest.raises(UnsafeSqlError, match='1000'):
        _bounded_rows(Result())


@pytest.mark.parametrize('value', [float('nan'), float('inf'), 10 ** 400, {'value': 'Canada'}, ['Canada'], 'x' * 513])
def test_reject_invalid_parameter_value(value):
    candidate = plan('SELECT COUNT(*) FROM Customer WHERE Country=:country')
    candidate['params'] = {'country': value}
    with pytest.raises(UnsafeSqlError):
        _validate_query(candidate, {'Customer'})


def test_string_filter_must_be_bound():
    with pytest.raises(UnsafeSqlError, match='命名参数'):
        _validate_query(plan("SELECT COUNT(*) FROM Customer WHERE Country='Canada'"), {'Customer'})
