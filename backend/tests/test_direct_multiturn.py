"""Application-handler checks without HTTP/event-loop sockets.

These exercise real SQL, retrieval and conversation orchestration. They do not
replace HTTP transport tests or live model evaluations.
"""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main
from app.conversation import ConversationStore, ConversationTurn
from app.database import Base, SalesRecord, SAMPLE_ROWS


@pytest.fixture
def isolated_app(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions() as session:
        for date, region, product, amount, refunded in SAMPLE_ROWS:
            session.add(SalesRecord(order_date=date, region=region, product=product,
                                    amount=amount, refunded=refunded))
        session.commit()
    store = ConversationStore()
    monkeypatch.setattr(main, "SessionLocal", sessions)
    monkeypatch.setattr(main, "conversations", store)
    monkeypatch.setattr(main, "model_settings", lambda: {"ready": False})
    yield store
    engine.dispose()


def ask(question, session="direct-session-01"):
    return main.ask(main.AskRequest(question=question, conversation_id=session))


def test_six_turn_hybrid_region_chain(isolated_app):
    first = ask("华东区 2024 年销售额是多少，同时统计口径是什么？")
    assert first["mode"] == "hybrid"
    for region, expected in (("华南", 185000), ("华北", 139000),
                             ("华东", 316000), ("华南", 185000), ("华东", 316000)):
        body = ask(f"那{region}呢？")
        assert body["mode"] == "hybrid"
        assert body["explanation"]["params"] == {"region": region, "year": "2024"}
        assert body["explanation"]["rows"][0]["value"] == expected
        assert any(s["document"] == "metric_definition.md" for s in body["explanation"]["sources"])


def test_ranking_survives_intervening_evidence_question(isolated_app):
    rows = [{"region": name, "net_sales": value} for name, value in
            (("华东", 316000), ("华南", 185000), ("华北", 139000))]
    isolated_app.put("direct-session-01", "各区域销售额排名", {
        "mode": "data", "answer": "区域排名", "explanation": {
            "intent": "regional_ranking", "rows": rows, "sql": "original ranking",
        },
    })
    assert ask("第二名呢？")["explanation"]["rows"] == [rows[1]]
    assert ask("这个结果的依据是什么？")["mode"] == "hybrid"
    assert ask("第三名呢？")["explanation"]["rows"] == [rows[2]]


def test_new_topic_does_not_reuse_old_ranking(isolated_app):
    isolated_app.put("direct-session-01", "各区域销售额排名", {
        "mode": "data", "explanation": {"intent": "regional_ranking",
        "rows": [{"region": "华东", "net_sales": 316000}]},
    })
    ask("华东区 2024 年销售额是多少？")
    with pytest.raises(HTTPException) as error:
        ask("第一名呢？")
    assert error.value.status_code == 422
