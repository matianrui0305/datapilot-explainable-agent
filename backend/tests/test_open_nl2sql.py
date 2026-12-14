import pytest

from app import open_nl2sql
from app.sql_guard import UnsafeSqlError


def test_open_plan_accepts_bound_readonly_query(monkeypatch):
    monkeypatch.setattr(open_nl2sql, "complete_json", lambda *args, **kwargs: {
        "action": "query", "intent": "canada_customer_count",
        "question_understanding": {"metric": "客户数", "dimensions": [], "filters": {"country": "Canada"}, "operation": "count"},
        "assumptions": [], "clarification_question": None,
        "sql": 'SELECT COUNT(*) AS value FROM "Customer" WHERE "Country" = :country',
        "params": {"country": "Canada"}, "answer_prefix": "加拿大客户数量",
        "used_tables": ["Customer"], "used_fields": ["Customer.Country"],
    })
    plan, retrieval = open_nl2sql.generate("加拿大听众有多少？")
    assert plan["params"] == {"country": "Canada"}
    assert any(item["table"] == "Customer" for item in retrieval["candidates"])


def test_open_plan_rejects_unbound_or_extra_parameters(monkeypatch):
    monkeypatch.setattr(open_nl2sql, "complete_json", lambda *args, **kwargs: {
        "action": "query", "intent": "bad", "sql": 'SELECT COUNT(*) FROM "Customer" WHERE "Country" = :country',
        "params": {}, "used_tables": ["Customer"], "used_fields": [],
    })
    with pytest.raises(UnsafeSqlError, match="参数"):
        open_nl2sql.generate("加拿大客户")


def test_open_plan_keeps_ambiguity_as_clarification(monkeypatch):
    monkeypatch.setattr(open_nl2sql, "complete_json", lambda *args, **kwargs: {
        "action": "clarify", "intent": "preference", "sql": None, "params": {},
        "clarification_question": "按购买数量还是消费金额判断最喜欢？",
        "assumptions": [], "used_tables": [], "used_fields": [],
    })
    plan, _ = open_nl2sql.generate("最喜欢哪种音乐？")
    assert plan["action"] == "clarify"
    assert "购买数量" in plan["clarification_question"]


def test_open_plan_rejects_undeclared_join(monkeypatch):
    monkeypatch.setattr(open_nl2sql, "complete_json", lambda *args, **kwargs: {
        "action": "query", "intent": "bad_join", "question_understanding": {}, "assumptions": [],
        "sql": 'SELECT COUNT(Customer.CustomerId) AS value FROM Customer JOIN Genre ON Customer.CustomerId = Genre.GenreId',
        "params": {}, "used_tables": ["Customer", "Genre"],
        "used_fields": ["Customer.CustomerId", "Genre.GenreId"],
    })
    with pytest.raises(UnsafeSqlError, match="连接关系"):
        open_nl2sql.generate("客户与音乐类型")


def test_execution_error_gets_one_guarded_model_repair(monkeypatch):
    monkeypatch.setattr(open_nl2sql, "complete_json", lambda *args, **kwargs: {
        "sql": 'SELECT COUNT(*) AS value FROM "Customer" WHERE "Country" = :country',
        "params": {"country": "Canada"}, "used_tables": ["Customer"],
        "used_fields": ["Customer.Country"], "repair_reason": "修正不存在的字段",
    })

    class Result:
        def all(self): return []
        def mappings(self): return [{"value": 8}]

    class Session:
        def __init__(self): self.calls = 0; self.rolled_back = False
        def execute(self, statement, params):
            self.calls += 1
            if self.calls == 1: raise RuntimeError("no such column: Customer.Nation")
            return Result()
        def rollback(self): self.rolled_back = True

    session = Session()
    plan = {"sql": 'SELECT COUNT(*) FROM "Customer" WHERE "Nation" = :country',
            "params": {"country": "Canada"}, "used_tables": ["Customer"],
            "used_fields": ["Customer.Nation"], "_allowed_tables": ["Customer"]}
    rows, validation = open_nl2sql.execute(session, plan)
    assert rows == [{"value": 8}]
    assert session.rolled_back is True
    assert validation["attempts"] == 2 and validation["repaired"] is True
    assert "Country" in plan["sql"]


def test_open_slang_ambiguity_is_forced_by_bounded_ontology(monkeypatch):
    calls = []
    def complete(*args, **kwargs):
        calls.append(args[0])
        return {
        'metric_candidates': [{'id': 'sales_volume', 'evidence': '人气可能表示购买量'},
                              {'id': 'sales_revenue', 'evidence': '人气也可能表示消费贡献'}],
        'entity_candidates': [{'id': 'Genre', 'evidence': '曲风'}], 'field_candidates': [],
        'operation': {'type': 'rank', 'top_k': 1},
        'ambiguous_slots': [{'slot': 'preference_metric', 'candidates': ['sales_volume', 'sales_revenue']}],
        'missing_slots': [], 'confidence': 0.9,
        }
    monkeypatch.setattr(open_nl2sql, 'complete_json', complete)
    plan, _ = open_nl2sql.generate('加拿大听众最火的曲风是什么？')
    assert plan['action'] == 'clarify'
    assert plan['pending_slot'] == 'preference_metric'
    assert len(plan['clarification_options']) == 2
    assert len(calls) == 1


def test_explicit_preference_metric_is_preserved_before_model_sql_planning(monkeypatch):
    calls = []
    def complete(system, payload, **kwargs):
        calls.append((system, payload))
        return {
            "action": "query", "intent": "canada_genre_by_quantity",
            "question_understanding": {"metric": "购买数量", "dimensions": ["音乐类型"],
                                       "filters": {"country": "Canada"}, "operation": "rank"},
            "assumptions": [], "clarification_question": None,
            "sql": ('SELECT Genre.Name AS genre, SUM(InvoiceLine.Quantity) AS quantity '
                    'FROM Customer JOIN Invoice ON Customer.CustomerId = Invoice.CustomerId '
                    'JOIN InvoiceLine ON Invoice.InvoiceId = InvoiceLine.InvoiceId '
                    'JOIN Track ON InvoiceLine.TrackId = Track.TrackId '
                    'JOIN Genre ON Track.GenreId = Genre.GenreId '
                    'WHERE Customer.Country = :country '
                    'GROUP BY Genre.GenreId, Genre.Name ORDER BY quantity DESC LIMIT 1'),
            "params": {"country": "Canada"}, "answer_prefix": "加拿大客户购买最多的音乐类型",
            "used_tables": ["Customer", "Invoice", "InvoiceLine", "Track", "Genre"],
            "used_fields": ["Customer.CustomerId", "Invoice.CustomerId", "Invoice.InvoiceId",
                            "InvoiceLine.InvoiceId", "InvoiceLine.TrackId", "InvoiceLine.Quantity",
                            "Track.TrackId", "Track.GenreId", "Genre.GenreId", "Genre.Name"],
        }
    monkeypatch.setattr(open_nl2sql, 'complete_json', complete)
    plan, _ = open_nl2sql.generate('加拿大客户最喜欢哪种音乐？补充条件：按购买数量')
    assert plan['params'] == {'country': 'Canada'}
    assert len(calls) == 1
    assert calls[0][1]['semantic_resolution']['metric_candidates'][0]['id'] == 'sales_volume'
def test_preference_entities_do_not_silently_change_generic_music_grain():
    candidates = [{"table": "Customer"}, {"table": "Track"}]
    generic = open_nl2sql._preference_entities("加拿大客户最喜欢的音乐", candidates)
    explicit = open_nl2sql._preference_entities("加拿大客户最喜欢的歌曲标题", candidates)
    assert {item["id"] for item in generic} == {"Customer", "Track"}
    assert "Track" in {item["id"] for item in explicit}


def test_genre_quantity_result_aliases_are_canonicalized():
    plan = {
        "sql": "SELECT Genre.Name, SUM(InvoiceLine.Quantity) FROM Genre JOIN InvoiceLine",
        "used_fields": ["Genre.Name", "InvoiceLine.Quantity"],
    }
    rows = open_nl2sql._canonical_rows([{"Name": "Rock", "SUM(InvoiceLine.Quantity)": 107}], plan)
    assert rows == [{"genre": "Rock", "quantity": 107}]
    assert plan["result_normalization"]["applied"] is True


