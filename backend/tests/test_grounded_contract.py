import pytest

from app import deepseek_client as client


@pytest.mark.parametrize("result", [
    {"answer": "结论", "citations": ["DOC1"], "insufficient": "false"},
    {"answer": "结论", "citations": [], "insufficient": False},
    {"answer": "结论", "citations": [{}], "insufficient": False},
    {"answer": "结论", "citations": ["DOC9"], "insufficient": False},
])
def test_reject_invalid_evidence_contract(monkeypatch, result):
    monkeypatch.setattr(client, "complete_json", lambda *a, **kw: result)
    with pytest.raises(client.DeepSeekError):
        client.generate_grounded_answer("问题", [{"snippet": "原文"}])


def test_insufficient_can_have_no_citations(monkeypatch):
    monkeypatch.setattr(client, "complete_json", lambda *a, **kw: {
        "answer": "证据不足", "citations": [], "insufficient": True,
    })
    assert client.generate_grounded_answer("问题", [])['insufficient'] is True
