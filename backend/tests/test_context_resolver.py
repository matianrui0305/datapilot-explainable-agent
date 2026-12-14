import pytest
from app import context_resolver as resolver
from app.conversation import ConversationTurn
from app.deepseek_client import DeepSeekError


def prior():
    return ConversationTurn('客户排名', {'explanation': {'rows': [{'name': 'Alice', 'amount': 200}, {'name': 'Bob', 'amount': 100}]}}, 0)


def test_valid_explicit_reference(monkeypatch):
    monkeypatch.setattr(resolver, 'complete_json', lambda *a, **kw: {'action': 'rewrite', 'resolved_question': 'Alice购买了哪些音乐？', 'row_ids': [0]})
    result = resolver.resolve('他们中的第一位买了什么？', prior())
    assert result['context']['referenced_rows'][0]['name'] == 'Alice'


@pytest.mark.parametrize('indexes, question', [([9], 'Alice购买记录'), ([True], 'Alice购买记录'), ([0], 'Charlie购买记录'), ([], 'Alice购买记录')])
def test_reject_invented_or_unbounded_reference(monkeypatch, indexes, question):
    monkeypatch.setattr(resolver, 'complete_json', lambda *a, **kw: {'action': 'rewrite', 'resolved_question': question, 'row_ids': indexes})
    with pytest.raises(DeepSeekError):
        resolver.resolve('他们买了什么？', prior())


def test_no_reference_never_calls_model(monkeypatch):
    monkeypatch.setattr(resolver, 'complete_json', lambda *a, **kw: pytest.fail('unexpected model call'))
    assert resolver.resolve('加拿大客户数量是多少？', prior()) is None
