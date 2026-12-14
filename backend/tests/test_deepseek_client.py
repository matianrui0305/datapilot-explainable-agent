import json

import pytest
from fastapi.testclient import TestClient

from app import deepseek_client
from app.deepseek_client import DeepSeekError, generate_grounded_answer, settings
from app.deepseek_client import _parse_json_object
from app.main import app


class FakeResponse:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": self.content}}]}


def configure(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_ENABLED", "true")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key-not-real")
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-test")


def test_model_status_never_exposes_api_key(monkeypatch):
    configure(monkeypatch)
    status = settings()
    assert status["ready"] is True
    assert "api_key" not in status
    assert "test-key-not-real" not in json.dumps(status)


def test_model_status_endpoint_reports_configuration_without_secret(monkeypatch):
    configure(monkeypatch)
    with TestClient(app) as client:
        body = client.get("/api/model-status").json()
    assert body["ready"] is True
    assert body["model"] == "deepseek-test"
    assert "api_key" not in body


def test_grounded_generation_accepts_only_known_citations(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setattr(deepseek_client.httpx, "post", lambda *args, **kwargs: FakeResponse('{"answer":"退款以确认金额为准。","citations":["DOC1"],"insufficient":false}'))
    result = generate_grounded_answer("退款口径是什么？", [{"document": "policy.md", "snippet": "退款以已确认金额为准。"}])
    assert result["answer"] == "退款以确认金额为准。"
    assert result["citations"] == ["DOC1"]
    assert result["model"] == "deepseek-test"


def test_unknown_model_citation_is_rejected(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setattr(deepseek_client.httpx, "post", lambda *args, **kwargs: FakeResponse('{"answer":"猜测答案","citations":["WEB"],"insufficient":false}'))
    with pytest.raises(DeepSeekError, match="无效证据"):
        generate_grounded_answer("问题", [{"document": "known.md", "snippet": "已知证据"}])


def test_json_parser_accepts_provider_fence_but_rejects_prose():
    assert _parse_json_object('```json\n{"ok": true}\n```') == {"ok": True}
    assert _parse_json_object('结果如下：{"ok": true}') == {"ok": True}
    with pytest.raises(DeepSeekError, match="JSON"):
        _parse_json_object("没有结构化结果")


def test_json_parser_repairs_smart_quotes_and_trailing_comma():
    assert _parse_json_object('说明：{“ok”: true,}') == {'ok': True}


def test_complete_json_retries_format_once(monkeypatch):
    configure(monkeypatch)
    replies = iter([FakeResponse('not json'), FakeResponse('{"ok":true}')])
    calls = []
    def fake_post(*args, **kwargs):
        calls.append(kwargs['json']['messages'][0]['content'])
        return next(replies)
    monkeypatch.setattr(deepseek_client.httpx, 'post', fake_post)
    assert deepseek_client.complete_json('planner', {'question': 'x'}) == {'ok': True}
    assert len(calls) == 2
    assert 'JSON 格式修复器' in calls[1]


def test_complete_json_retries_one_transient_network_failure(monkeypatch):
    configure(monkeypatch)
    replies = iter([deepseek_client.httpx.ConnectError('temporary'),
                    FakeResponse('{"ok":true}')])
    calls = []
    def fake_post(*args, **kwargs):
        calls.append(1)
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(deepseek_client.httpx, 'post', fake_post)
    assert deepseek_client.complete_json('planner', {'question': 'x'}) == {'ok': True}
    assert len(calls) == 2
