from fastapi.testclient import TestClient

from app.conversation import ConversationStore, ConversationTurn, ranking_follow_up, requested_rank, scope_follow_up, merge_pending_reply, resolve_pending_selection
from app.main import app


def test_requested_rank_accepts_short_natural_followups():
    assert requested_rank("那第二名呢？") == 2


def test_contract_source_reply_does_not_pollute_executable_question():
    pending = {"original_question": "销售额是多少？", "slot": "semantic_contract_source"}
    executable, lookup = merge_pending_reply(pending, "采用 财务口径A.md（第 1 页）")
    assert executable == "销售额是多少？"
    assert "财务口径A.md" in lookup


def test_regular_pending_reply_remains_an_executable_condition():
    pending = {"original_question": "加拿大客户最喜欢哪种音乐？", "slot": "preference_metric"}
    executable, lookup = merge_pending_reply(pending, "按购买数量")
    assert executable == lookup
    assert "补充条件：按购买数量" in executable


def test_count_entity_option_becomes_complete_question_instead_of_looping():
    pending = {
        "original_question": "数量是多少？",
        "slot": "count_entity",
        "options": [
            {"value": "Customer", "label": "客户"},
            {"value": "Invoice", "label": "订单"},
        ],
    }
    executable, lookup = merge_pending_reply(pending, "客户")
    assert executable == "客户数量是多少？"
    assert lookup == executable


def test_count_metric_option_closes_existing_metric_clarification():
    pending = {
        "original_question": "数量是多少？；补充条件：客户",
        "slot": "metric",
        "options": [
            {"value": "count_customer", "label": "客户数量"},
            {"value": "count_invoice", "label": "订单数量"},
        ],
    }
    executable, lookup = merge_pending_reply(pending, "客户数量")
    assert executable == "客户数量是多少？"
    assert lookup == executable


def test_structured_selection_preserves_country_and_records_slot():
    pending = {
        "original_question": "加拿大数量是多少？",
        "slot": "count_entity",
        "options": [{"value": "Customer", "label": "客户"}],
    }
    resolved = resolve_pending_selection(pending, "客户")
    assert resolved["question"] == "加拿大客户数量是多少？"
    assert resolved["resolved_slots"] == {
        "count_entity": {"value": "Customer", "label": "客户"},
    }


def test_second_structured_selection_keeps_prior_slots_and_year():
    pending = {
        "original_question": "2024年销售额排名",
        "slot": "ranking_dimension",
        "resolved_slots": {"metric": {"value": "net_sales", "label": "净销售额"}},
        "options": [{"value": "country", "label": "国家"}],
    }
    resolved = resolve_pending_selection(pending, "国家")
    assert "2024年" in resolved["question"]
    assert "国家" in resolved["question"]
    assert set(resolved["resolved_slots"]) == {"metric", "ranking_dimension"}


def test_count_entity_clarification_resumes_to_data_answer():
    with TestClient(app) as client:
        first = client.post("/api/ask", json={"question": "数量是多少？"}).json()
        second = client.post("/api/ask", json={
            "question": "客户",
            "conversation_id": first["conversation_id"],
        })
    assert second.status_code == 200
    body = second.json()
    assert body["mode"] == "data"
    assert "59" in body["answer"]


def test_region_followup_reuses_previous_year_and_metric():
    with TestClient(app) as client:
        first = client.post("/api/ask", json={"question": "华东区 2024 年销售额是多少？"})
        conversation_id = first.json()["conversation_id"]
        second = client.post("/api/ask", json={"question": "那华南呢？", "conversation_id": conversation_id})
    assert second.status_code == 200
    body = second.json()
    assert "185000.00" in body["answer"]
    assert body["explanation"]["params"] == {"region": "华南", "year": "2024"}
    assert body["explanation"]["context"]["replaced"] == {"region": "华南"}
    assert requested_rank("第3名是谁") == 3
    assert requested_rank("各国家销售额排名") is None


def test_country_followup_reuses_metric_and_replaces_country():
    with TestClient(app) as client:
        first = client.post("/api/ask", json={"question": "美国销售额是多少？"}).json()
        second = client.post("/api/ask", json={"question": "那加拿大呢？", "conversation_id": first["conversation_id"]})
    assert second.status_code == 200
    body = second.json()
    assert "303.96" in body["answer"]
    assert body["explanation"]["params"] == {"country": "Canada"}
    assert body["explanation"]["context"]["reused"] == ["metric", "dataset_scope"]
    assert body["explanation"]["context"]["replaced"] == {"country": "加拿大"}


def test_ranking_followup_reuses_previous_rows_and_sql():
    with TestClient(app) as client:
        first = client.post("/api/ask", json={"question": "各国家销售额排名"}).json()
        second = client.post("/api/ask", json={"question": "那第二名呢？", "conversation_id": first["conversation_id"]})
    assert second.status_code == 200
    body = second.json()
    assert body["conversation_id"] == first["conversation_id"]
    assert body["answer"].startswith("第 2 名是")
    assert body["explanation"]["context"]["previous_question"] == "各国家销售额排名"
    assert body["explanation"]["sql"] == first["explanation"]["sql"]
    assert len(body["explanation"]["rows"]) == 1


def test_open_ranking_followup_renders_generic_row():
    previous = ConversationTurn("各城市客户消费排名", {"mode": "data", "answer": "排名", "explanation": {
        "intent": "open_city_ranking", "schema_retrieval": {"scope": "expanded"},
        "question_understanding": {"operation": "rank"}, "rows": [{"city": "A", "total": 20}, {"city": "B", "total": 10}],
    }}, 1.0)
    result = ranking_follow_up("第二名呢？", previous)
    assert result["answer"] == "第 2 名是：city=B，total=10。"


def test_ranking_context_survives_six_consecutive_turns():
    with TestClient(app) as client:
        initial = client.post("/api/ask", json={"question": "各国家销售额排名"}).json()
        session = initial["conversation_id"]
        original = initial["explanation"]["rows"]
        for rank in (2, 3, 1, 4, 5):
            response = client.post("/api/ask", json={
                "question": f"第{rank}名是谁？", "conversation_id": session,
            })
            assert response.status_code == 200
            body = response.json()
            assert body["explanation"]["rows"] == [original[rank - 1]]
            assert body["explanation"]["ranking_rows"] == original
            assert body["explanation"]["sql"] == initial["explanation"]["sql"]


def test_ranking_six_turns_without_network():
    rows = [{"country": str(i), "total": float(100 - i)} for i in range(6)]
    previous = ConversationTurn("各国家销售额排名", {"mode": "data", "explanation": {
        "intent": "country_sales", "rows": rows, "sql": "original query",
    }}, 1.0)
    for rank in (2, 3, 1, 4, 5):
        result = ranking_follow_up(f"第{rank}名是谁？", previous)
        assert result["explanation"]["rows"] == [rows[rank - 1]]
        assert result["explanation"]["ranking_rows"] == rows
        previous = ConversationTurn(f"第{rank}名是谁？", result, 1.0)


def test_followup_without_context_is_rejected_instead_of_guessed():
    with TestClient(app) as client:
        response = client.post("/api/ask", json={"question": "那第二名呢？", "conversation_id": "missing-session"})
    assert response.status_code == 422
    assert "没有上一轮" in response.json()["detail"]


def test_conversation_store_has_a_hard_session_limit():
    store = ConversationStore(ttl_seconds=60, max_sessions=2)
    store.put("session01", "q1", {"answer": "a1"})
    store.put("session02", "q2", {"answer": "a2"})
    store.put("session03", "q3", {"answer": "a3"})
    assert store.get("session01") is None
    assert store.get("session03").response["answer"] == "a3"
