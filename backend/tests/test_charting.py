# -*- coding: utf-8 -*-
"""图表规格：后端只输出可核对的 JSON，不负责绘制。"""
from fastapi.testclient import TestClient
import pytest

from app.charting import build_chart
from app.main import app


def _ask(question: str) -> dict:
    with TestClient(app) as client:
        return client.post('/api/ask', json={'question': question}).json()


def test_monthly_series_is_a_line_chart():
    body = _ask('2024年每个月的销售额是多少？')
    chart = body['explanation']['chart']
    assert chart['type'] == 'line'
    assert len(chart['points']) == 12
    assert chart['unit'] == '元'
    # 折线数值必须与 SQL 结果一致，不允许另算一套
    assert [point['y'] for point in chart['points']] == [
        row['revenue'] for row in body['explanation']['rows']]


def test_category_series_stays_a_bar_chart():
    # 横轴是国家而不是时间，不能被画成折线
    body = _ask('各国家客户数量是多少？')
    assert body['explanation']['chart']['type'] == 'bar'


def test_two_dimension_question_returns_a_sankey():
    body = _ask('各国家各音乐类型的销售额分布？')
    chart = body['explanation']['chart']
    assert chart['type'] == 'sankey'
    assert chart['source_label'] == '国家'
    assert chart['target_label'] == '音乐类型'
    assert len(chart['links']) >= 10
    assert all(link['value'] > 0 for link in chart['links'])
    ids = {node['id'] for node in chart['nodes']}
    assert all(link['source'] in ids and link['target'] in ids for link in chart['links'])
    assert any(node['label'].startswith('其他') for node in chart['nodes'])


def test_year_flow_is_ordered_chronologically():
    body = _ask('各年份各音乐类型的销量分布？')
    chart = body['explanation']['chart']
    years = [node['label'] for node in chart['nodes'] if node['level'] == 0]
    assert years == sorted(years)


def test_share_question_returns_a_donut_with_other_bucket():
    body = _ask('各国家销售额占比')
    chart = body['explanation']['chart']
    assert chart['type'] == 'donut'
    assert chart['segments'][-1]['label'] == '其他'
    # 环图合计必须等于结果合计，不能少算被折叠的尾部
    assert sum(segment['value'] for segment in chart['segments']) == pytest.approx(
        sum(row['total'] for row in body['explanation']['rows']), abs=0.05)


def test_scalar_answer_has_no_chart():
    body = _ask('音乐商店总销售额是多少？')
    assert 'chart' not in body['explanation']


def test_chart_builder_ignores_single_row():
    assert build_chart('country_sales', '各国家销售额', ['country', 'total'],
                       [{'country': 'USA', 'total': 523.06}]) is None
