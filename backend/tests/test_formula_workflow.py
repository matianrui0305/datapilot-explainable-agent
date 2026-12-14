import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.document_formula import FormulaError
from app.formula_workflow import run


@pytest.fixture
def session():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE sales_records (amount NUMERIC, refunded NUMERIC, order_date TEXT, region TEXT)'))
        connection.execute(text("INSERT INTO sales_records VALUES (100,20,'2024-01-01','华东'),(50,5,'2024-02-01','华东'),(70,0,'2024-01-01','华南')"))
    with Session(engine) as value:
        yield value
    engine.dispose()


def formula(expression='订单金额 - 退款金额', parameters=None):
    return {'parameters': parameters or ['订单金额', '退款金额'], 'expression': expression,
            'document': 'test.md', 'page': 1, 'sha256': 'source-hash'}


def test_sql_values_actually_supply_document_formula(session):
    result = run(session, formula(), {'订单金额': 'gross_sales', '退款金额': 'confirmed_refunds'}, {}, 2024, '华东')
    assert float(result['result']) == 125
    assert result['database_result']['source_rows'] == 2
    assert result['inputs'] == {'订单金额': '150', '退款金额': '25'}
    assert result['params'] == {'year': '2024', 'region': '华东'}
    assert result['steps'][0]['sha256'] == 'source-hash'
    assert result['parameter_sources']['订单金额']['binding'] == 'user_confirmed'


def test_manual_parameter_can_combine_with_database_value(session):
    result = run(session, formula('收入 * (1 + 增长率)', ['收入', '增长率']),
                 {'收入': 'net_sales'}, {'增长率': '0.1'}, 2024, '华东')
    assert float(result['result']) == 137.5


@pytest.mark.parametrize('bindings,manual,year,region', [
    ({'订单金额':'gross_sales'}, {}, 2024, '华东'),
    ({'订单金额':'gross_sales','退款金额':'confirmed_refunds'}, {'退款金额':1}, 2024, '华东'),
    ({'订单金额':'SUM(amount);DELETE','退款金额':'confirmed_refunds'}, {}, 2024, '华东'),
    ({'订单金额':'gross_sales','退款金额':'confirmed_refunds'}, {}, 2023, '华东'),
    ({'订单金额':'gross_sales','退款金额':'confirmed_refunds'}, {}, 2024, '华西'),
])
def test_invalid_bindings_or_scope_never_execute(session, monkeypatch, bindings, manual, year, region):
    monkeypatch.setattr(session, 'execute', lambda *args, **kwargs: pytest.fail('invalid input reached SQL'))
    with pytest.raises(FormulaError):
        run(session, formula(), bindings, manual, year, region)


def test_missing_scope_data_is_not_zero(session):
    with pytest.raises(FormulaError, match='没有记录'):
        run(session, formula(), {'订单金额':'gross_sales','退款金额':'confirmed_refunds'}, {}, 2024, '华北')


def test_http_workflow_uses_current_document_and_real_database(session, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app import main
    monkeypatch.setattr(main, 'SessionLocal', lambda: Session(session.bind))
    with TestClient(app) as client:
        catalog = client.get('/api/formulas').json()['formulas']
        chosen = next(item for item in catalog if item['name'] == '净销售额' and item['document'] == 'operating_formulas.md')
        response = client.post('/api/workflows/sql-formula', json={
            'formula_id': chosen['id'], 'bindings': {'订单金额':'gross_sales','已确认退款金额':'confirmed_refunds'},
            'year': 2024, 'region':'华东'})
        assert response.status_code == 200, response.text
        data = response.json()
        assert float(data['result']) == 125
        assert data['formula']['sha256'] == chosen['sha256']
        assert data['workflow'] == 'sql_to_document_formula'
        assert client.get('/api/workflows/formula-metrics').json()['requires_user_confirmed_bindings']


def test_http_rejects_stale_formula_id():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        response = client.post('/api/workflows/sql-formula', json={
            'formula_id':'0'*24, 'bindings':{'收入':'net_sales'}, 'year':2024})
        assert response.status_code == 404
