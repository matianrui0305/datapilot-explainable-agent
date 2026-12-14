import pytest
from fastapi.testclient import TestClient
from app.main import app

@pytest.mark.parametrize('question,key,expected', [
    ('客户数量是多少？', 'value', 59),
    ('消费最高的客户是谁？', 'total', 49.62),
    ('消费最多的客户是谁？', 'total', 49.62),
    ('哪个客户花钱最多？', 'total', 49.62),
    ('购买金额最大的客户是谁？', 'total', 49.62),
    ('销量最高的音乐类型是什么？', 'quantity', 835),
    ('各国家销售额排名', 'total', 523.06),
    ('音乐商店总销售额是多少？', 'value', 2328.60),
    ('音乐商店有多少张订单？', 'value', 412),
    ('音乐商店客单价是多少？', 'value', 5.65),
    ('销量最高的艺术家是谁？', 'quantity', 140),
    ('销量最高的专辑是什么？', 'quantity', 27),
    ('各音乐类型销售额排名', 'revenue', 826.65),
    ('美国销售额是多少？', 'value', 523.06),
    ('加拿大客户数量是多少？', 'value', 8),
])
def test_music_answers(question, key, expected):
    with TestClient(app) as client:
        response = client.post('/api/ask', json={'question': question})
        assert response.status_code == 200
        body = response.json()
        assert body['mode'] == 'data'
        assert body['explanation']['rows'][0][key] == pytest.approx(expected)
        assert '官方 Chinook 1.4.5' in body['explanation']['data_source']

def test_country_filters_are_parameterized_and_explainable():
    with TestClient(app) as client:
        body = client.post('/api/ask', json={'question': '美国销售额是多少？'}).json()
        explanation = body['explanation']
        assert explanation['params'] == {'country': 'USA'}
        assert ':country' in explanation['sql']
        assert any(item['canonical'] == 'country=USA' for item in explanation['elements'])
        assert explanation['semantic_validation']['status'] == 'passed'


def test_customer_spend_language_is_composed_from_semantic_slots():
    from app.nl2sql import plan
    from app.clarification_policy import required_clarification
    sql_plan = plan('哪个顾客花钱最少？')
    slots = sql_plan.semantic_slots
    assert slots['entity'] == 'customer'
    assert slots['metric'] == 'total_spend'
    assert slots['operation'] == 'ranking'
    assert slots['direction'] == 'ascending'
    assert slots['limit'] == 1
    assert 'ORDER BY total ASC' in sql_plan.sql
    assert required_clarification('哪个顾客花钱最少？', []) is None

def test_official_dataset_integrity():
    with TestClient(app) as client:
        data = client.get('/api/dataset').json()
        assert data['counts']['Track'] == 3503
        assert data['counts']['Invoice'] == 412
        assert data['counts']['InvoiceLine'] == 2240


def test_avg_tracks_per_invoice_is_not_swallowed_by_invoice_count():
    with TestClient(app) as client:
        body = client.post('/api/ask', json={'question': '平均每张订单有多少首曲目？'}).json()
        assert body['mode'] == 'data'
        assert body['explanation']['intent'] == 'avg_tracks_per_invoice'
        assert body['explanation']['rows'][0]['value'] == pytest.approx(5.44)
        assert body['explanation']['sql'].count('FROM') == 1


def test_two_period_revenue_growth_rate_is_answered():
    with TestClient(app) as client:
        body = client.post('/api/ask', json={'question': '2023到2024年销售额增长率是多少？'}).json()
        assert body['mode'] == 'data'
        assert body['explanation']['intent'] == 'growth_rate'
        assert body['explanation']['params'] == {'base_year': '2023', 'current_year': '2024'}
        assert body['explanation']['semantic_validation']['status'] == 'passed'
        assert '增长率为' in body['answer']


def test_single_period_growth_rate_still_asks_for_the_other_period():
    with TestClient(app) as client:
        body = client.post('/api/ask', json={'question': '2024年销售额增长率是多少？'}).json()
        assert body['mode'] == 'clarification'
        assert '基期' in body['answer']
