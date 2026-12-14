from app.conversation import ConversationStore


def test_last_turn_survives_store_restart(tmp_path):
    path = tmp_path / "conversations.json"
    first = ConversationStore(path=path)
    first.put("session_123", "原问题", {"mode": "clarification", "explanation": {"pending_task": {"status": "waiting_for_clarification"}}})
    restored = ConversationStore(path=path).get("session_123")
    assert restored is not None
    assert restored.question == "原问题"
    assert restored.response["explanation"]["pending_task"]["status"] == "waiting_for_clarification"
