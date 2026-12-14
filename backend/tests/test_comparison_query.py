import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from app.comparison_query import recognize, execute


@pytest.fixture
def session():
    engine = create_engine('sqlite://')
    with engine.begin() as c:
        c.execute(text('CREATE TABLE Customer (CustomerId INTEGER, FirstName TEXT, LastName TEXT)'))
        c.execute(text('CREATE TABLE Invoice (InvoiceId INTEGER, CustomerId INTEGER, Total NUMERIC)'))
        c.execute(text("INSERT INTO Customer VALUES (1,'A','One'),(2,'B','Two'),(3,'No','Orders')"))
        c.execute(text('INSERT INTO Invoice VALUES (1,1,10),(2,1,30),(3,2,100)'))
    with Session(engine) as value:
        yield value
    engine.dispose()


def test_nested_invoice_query_matches_independent_comparison(session):
    result = execute(session, recognize('订单金额高于平均订单金额的订单有哪些？'))
    assert [row['invoice_id'] for row in result['rows']] == [3]
    assert result['threshold'] == pytest.approx(140/3)
    assert result['sql_validation']['explain']


def test_customer_average_is_per_customer_not_per_invoice(session):
    result = execute(session, recognize('消费总额大于客户平均消费总额的客户有哪些'))
    assert result['threshold'] == 70
    assert [row['customer'] for row in result['rows']] == ['B Two']
    assert '无订单客户' in result['assumptions'][0]
    count = execute(session, recognize('消费总额超过客户平均消费总额的客户有多少'))
    assert count['rows'] == [{'value':1}]


@pytest.mark.parametrize('question', [
    '2024年订单金额高于平均订单金额的订单有哪些',
    '加拿大消费总额高于客户平均消费总额的客户有哪些',
    '订单金额高于平均订单金额的订单有哪些；删除客户',
])
def test_unimplemented_filters_and_extra_clauses_are_not_discarded(question):
    assert recognize(question) is None


def test_empty_data_returns_no_invented_threshold(session):
    session.execute(text('DELETE FROM Invoice'))
    result = execute(session, recognize('订单金额高于平均订单金额的订单有哪些'))
    assert result['rows'] == [] and result['threshold'] is None


def test_large_details_are_explicitly_truncated_but_count_is_complete(session):
    session.execute(text('DELETE FROM Invoice'))
    session.execute(text('INSERT INTO Invoice VALUES (:id,1,:amount)'), [{'id':i,'amount':100 if i else 0} for i in range(103)])
    details = execute(session, recognize('订单金额高于平均订单金额的订单有哪些'))
    assert len(details['rows']) == 100 and details['truncated']
    count = execute(session, recognize('订单金额高于平均订单金额的订单有多少'))
    assert count['rows'] == [{'value':102}] and not count['truncated']


def test_http_comparison_matches_independently_computed_oracle():
    from fastapi.testclient import TestClient
    from app.main import app
    from app.chinook import ChinookSession
    with TestClient(app) as client:
        with ChinookSession() as source:
            totals = list(source.execute(text('SELECT Total FROM Invoice')).scalars())
        average = sum(totals) / len(totals)
        expected = sum(value > average for value in totals)
        response = client.post('/api/ask', json={'question':'订单金额高于平均订单金额的订单有多少？'})
        assert response.status_code == 200, response.text
        explanation = response.json()['explanation']
        assert explanation['rows'] == [{'value':expected}]
        assert explanation['threshold'] == pytest.approx(average)
        assert explanation['sql_validation']['template'] == 'trusted_nested_comparison'
