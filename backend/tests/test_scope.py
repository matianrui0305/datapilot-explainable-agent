import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.nl2sql import plan

@pytest.mark.parametrize('question', [
    '明天天气怎么样？', '删除所有客户', '2023年销售额是多少？',
    '2025年消费最高的客户是谁？', '日本客户数量是多少？',
    '华西区2024年销售额是多少？', '2024年利润是多少？',
    '客户平均年龄是多少？',
])
def test_unsupported_never_executes_sql(question, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('Unsupported question reached SQL execution')
    monkeypatch.setattr('app.main.execute', forbidden)
    with TestClient(app) as client:
        result = client.post('/api/ask', json={'question': question})
        assert result.status_code == (403 if question == '删除所有客户' else 422)
        expected = '只允许只读查询' if question == '删除所有客户' else '尚不支持'
        assert expected in result.json()['detail']


@pytest.mark.parametrize('question,genre', [
    ('摇滚音乐类型销量是多少？', 'Rock'),
    ('拉丁音乐类型销量是多少？', 'Latin'),
    ('爵士音乐类型销量是多少？', 'Jazz'),
])
def test_genre_metric_is_supported_and_filtered(question, genre):
    """指定音乐类型的指标现在是支持能力：必须答对，且 SQL 真的按类型过滤。

    历史上这类问句要么被拒绝、要么被静默答成"全部类型排名第一名"，两种都不可接受。
    """
    query = plan(question)
    assert query.params == {'genre': genre}
    assert ':genre' in query.sql
    with TestClient(app) as client:
        result = client.post('/api/ask', json={'question': question})
        assert result.status_code == 200
        body = result.json()
        assert body['mode'] == 'data'
        rows = body['explanation']['rows']
        assert rows and list(rows[0].values())[0] is not None

def test_ranking_preserves_year_filter():
    query = plan('2024年各区域销售额排名')
    assert query.params == {'year': '2024'}
    assert ':year' in query.sql
