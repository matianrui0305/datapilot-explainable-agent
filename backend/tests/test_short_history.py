from app.conversation import ConversationStore, select_history


def response(name):
    return {'mode': 'data', 'explanation': {'rows': [{'name': name}]}}


def test_bounded_history_roundtrip_and_isolation(tmp_path):
    path = tmp_path / 'memory.json'
    store = ConversationStore(path=path)
    for i in range(9):
        store.put('session1', f'问题{i}', response(f'客户{i}'))
    store.put('session2', '别的会话', response('其他客户'))
    restored = ConversationStore(path=path)
    latest = restored.get('session1')
    assert len(latest.history) == 5
    question, prior, distance = select_history('上上轮，他们买什么？', latest)
    assert (question, prior.question, distance) == ('他们买什么？', '问题7', 2)
    assert select_history('倒数第六轮：第二名呢？', latest)[1].question == '问题3'
    assert select_history('倒数第七轮：第二名呢？', latest)[1] is None
    assert select_history('上上轮：第二名呢？', restored.get('session2'))[1] is None
    prior.response['explanation']['rows'][0]['name'] = '篡改'
    assert restored.get('session1').history[-1]['response']['explanation']['rows'][0]['name'] == '客户7'
    restored.clear('session1')
    assert restored.get('session1') is None


def test_oversized_history_is_unavailable_without_losing_position():
    store = ConversationStore()
    store.put('session1', '大结果', {'mode': 'data', 'answer': 'a' * 65000})
    store.put('session1', '新问题', response('Alice'))
    assert select_history('上上轮：他们是谁？', store.get('session1'))[1] is None


def test_normal_question_does_not_search_old_topics():
    store = ConversationStore()
    store.put('session1', '客户', response('Alice'))
    latest = store.get('session1')
    assert select_history('华南销售额是多少？', latest) == ('华南销售额是多少？', latest, None)


def test_history_selection_executes_against_selected_turn(monkeypatch):
    from app import main
    from app.database import init_db
    from app.chinook import init_chinook
    init_db()
    init_chinook()
    monkeypatch.setattr(main, 'conversations', ConversationStore())
    monkeypatch.setattr(main, 'model_settings', lambda: {'ready': False})
    first = main.ask(main.AskRequest(question='华东区 2024 年销售额是多少？'))
    session = first['conversation_id']
    main.ask(main.AskRequest(question='客户数量是多少？', conversation_id=session))
    result = main.ask(main.AskRequest(question='上上轮，那华南呢？', conversation_id=session))
    assert result['explanation']['params'] == {'region': '华南', 'year': '2024'}
    assert result['explanation']['context']['history_distance'] == 2
    assert '185000.00' in result['answer']
    unavailable = main.ask(main.AskRequest(question='倒数第九轮：第二名呢？', conversation_id=session))
    assert unavailable['mode'] == 'clarification'
    assert unavailable['explanation']['requested_history_distance'] == 9
