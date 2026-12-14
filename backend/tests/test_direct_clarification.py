from app import main
from app.conversation import ConversationStore


def test_hybrid_clarification_is_suspended_and_cancelable(monkeypatch):
    store = ConversationStore()
    monkeypatch.setattr(main, "conversations", store)
    monkeypatch.setattr(main, "model_settings", lambda: {"ready": True})
    monkeypatch.setattr(main, "route", lambda q: "hybrid")
    monkeypatch.setattr(main, "generate_open_plan", lambda q: (
        {"action": "clarify", "clarification_question": "按数量还是金额？"}, {}))
    first = main.ask(main.AskRequest(question="加拿大客户最喜欢的音乐及其文档依据", conversation_id="clarify-test"))
    assert first["mode"] == "clarification"
    pending = store.get("clarify-test").response['explanation']['pending_task']
    assert pending['status'] == 'waiting_for_clarification'
    second = main.ask(main.AskRequest(question="取消", conversation_id="clarify-test"))
    assert "已取消" in second['answer']
    assert store.get("clarify-test") is None


def test_explicit_new_topic_does_not_merge_pending_question(monkeypatch):
    store = ConversationStore()
    store.put('clarify-topic', '旧问题', {'mode': 'clarification', 'explanation': {
        'pending_task': {'original_question': '旧问题', 'status': 'waiting_for_clarification'},
    }})
    monkeypatch.setattr(main, 'conversations', store)
    monkeypatch.setattr(main, 'model_settings', lambda: {'ready': False})
    questions = []
    def record_route(question):
        questions.append(question)
        return {'mode': 'document', 'reason': 'test', 'channels': {},
                'sources': [{'snippet': '统计口径', 'document': '规则.txt'}]}
    monkeypatch.setattr(main, 'decide_route', record_route)
    monkeypatch.setattr(main, 'search', lambda *a, **kw: [{'snippet': '统计口径', 'document': '规则.txt'}])
    response = main.ask(main.AskRequest(question='换个问题：销售额的统计口径是什么？', conversation_id='clarify-topic'))
    assert questions == ['销售额的统计口径是什么？']
    assert response['mode'] != 'clarification'


def test_complete_business_question_automatically_replaces_pending_task(monkeypatch):
    store = ConversationStore()
    store.put('clarify-auto-topic', '音乐商店销售额是多少？', {'mode': 'clarification', 'explanation': {
        'pending_task': {
            'original_question': '音乐商店销售额是多少？', 'status': 'waiting_for_clarification',
            'slot': 'metric', 'options': [
                {'value': 'line_sales_revenue', 'label': '曲目维度销售收入'},
                {'value': 'sales_revenue', 'label': '销售收入'},
            ],
        },
    }})
    monkeypatch.setattr(main, 'conversations', store)
    monkeypatch.setattr(main, 'model_settings', lambda: {'ready': False})
    response = main.ask(main.AskRequest(
        question='消费最高的客户是谁？', conversation_id='clarify-auto-topic'))
    assert response['mode'] == 'data'
    assert response['explanation']['intent'] == 'top_customer'
    assert 'Helena' in response['answer']
