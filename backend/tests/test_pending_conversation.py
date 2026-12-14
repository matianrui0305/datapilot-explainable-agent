from fastapi.testclient import TestClient

from app.main import app


def test_open_clarification_is_suspended_then_cancelled(monkeypatch):
    monkeypatch.setattr("app.main.model_settings", lambda: {"ready": True})
    monkeypatch.setattr("app.main.generate_open_plan", lambda question: ({
        "action": "clarify", "clarification_question": "流水按销售额还是回款额？", "assumptions": []
    }, {"method": "test", "scope": "focused", "candidates": []}))
    with TestClient(app) as client:
        first = client.post("/api/ask", json={"question": "查询今年流水"}).json()
        assert first["mode"] == "clarification"
        assert first["explanation"]["pending_task"]["status"] == "waiting_for_clarification"
        cancelled = client.post("/api/ask", json={"question": "取消", "conversation_id": first["conversation_id"]}).json()
        assert "已取消" in cancelled["answer"]


def test_pending_reply_is_merged_into_original_question(monkeypatch):
    monkeypatch.setattr("app.main.model_settings", lambda: {"ready": True})
    # Isolate the generic pending-task state machine; deterministic semantic
    # gates are verified independently.
    monkeypatch.setattr("app.main.required_clarification", lambda *args, **kwargs: None)
    captured = []
    def fake_plan(question):
        captured.append(question)
        if len(captured) == 1:
            return ({"action": "clarify", "clarification_question": "按购买数量还是消费金额？", "assumptions": []}, {"method": "test", "scope": "focused", "candidates": []})
        return ({
            "action": "query", "intent": "preference", "answer_prefix": "结果", "assumptions": [],
            "question_understanding": {}, "sql": 'SELECT COUNT(*) AS value FROM "Customer"',
            "params": {}, "used_tables": ["Customer"], "used_fields": ["Customer.CustomerId"],
        }, {"method": "test", "scope": "focused", "candidates": []})
    monkeypatch.setattr("app.main.generate_open_plan", fake_plan)
    monkeypatch.setattr("app.main.execute_open_plan", lambda session, plan: ([{"value": 59}], {"status": "passed"}))
    with TestClient(app) as client:
        first = client.post("/api/ask", json={"question": "听众偏好是什么"}).json()
        second = client.post("/api/ask", json={"question": "按购买数量", "conversation_id": first["conversation_id"]})
    assert second.status_code == 200
    assert "补充条件：按购买数量" in captured[1]
    assert second.json()["explanation"]["context"]["pending_task_resolved"]["user_reply"] == "按购买数量"


def test_two_independent_ambiguities_are_resolved_without_losing_first_reply():
    with TestClient(app) as client:
        first = client.post('/api/ask', json={
            'question': '加拿大客户最喜欢哪种音乐？'
        }).json()
        assert first['explanation']['pending_task']['slot'] == 'preference_metric'

        second = client.post('/api/ask', json={
            'question': '购买数量', 'conversation_id': first['conversation_id']
        }).json()
        pending = second['explanation']['pending_task']
        assert pending['slot'] == 'preference_dimension'
        assert '购买数量' in pending['original_question']
        assert {item['label'] for item in pending['options']} == {
            '按音乐类型', '按具体曲目', '按艺术家', '按专辑'
        }
