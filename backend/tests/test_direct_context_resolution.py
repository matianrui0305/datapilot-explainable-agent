from app import main
from test_direct_multiturn import isolated_app


def test_model_rewrite_then_real_sql_is_explained(isolated_app, monkeypatch):
    isolated_app.put('semantic-session', '区域排名', {'mode': 'data', 'explanation': {
        'rows': [{'region': '华南', 'net_sales': 185000}], 'intent': 'regional_ranking',
    }})
    monkeypatch.setattr(main, 'model_settings', lambda: {'ready': True})
    monkeypatch.setattr('app.context_resolver.complete_json', lambda *a, **kw: {
        'action': 'rewrite', 'resolved_question': '华南区2024年销售额是多少？', 'row_ids': [0],
    })
    response = main.ask(main.AskRequest(question='这些区域的销售额呢？', conversation_id='semantic-session'))
    assert response['mode'] == 'data'
    assert response['explanation']['rows'][0]['value'] == 185000
    context = response['explanation']['context']
    assert context['method'] == 'bounded_model_reference_resolution'
    assert context['row_ids'] == [0]
