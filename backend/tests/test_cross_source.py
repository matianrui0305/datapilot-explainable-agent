import pytest

from app.cross_source import retrieval_context
from app import rag


def test_unrelated_business_document_is_not_database_evidence():
    from app.cross_source import qualified_sources
    context = retrieval_context('音乐类型的依据', [{'genre': 'Rock'}])
    sources = [
        {'document': 'service.html', 'snippet': '客户购买产品后享受保修。'},
        {'document': 'music.md', 'snippet': 'Rock 类型的业务说明。'},
        {'document': 'metrics.md', 'snippet': '购买数量以订单明细为准。'},
    ]
    assert qualified_sources(sources, context, []) == [sources[1]]
    assert qualified_sources(sources, context, [{'document': 'metrics.md'}]) == sources[1:]


@pytest.mark.parametrize("field,value", [
    ("customer", "Alice Chen"), ("genre", "Rock"), ("artist", "AC/DC"),
    ("album", "For Those About To Rock"), ("region", "华南"),
])
def test_result_entity_drives_retrieval(field, value, monkeypatch):
    question = "查询第一名并解释依据"
    corpus = [
        {"dataset": "test", "document": "specific.txt", "content": f"{value} 查询第一名并解释依据。其业务说明和策略记录。"},
        {"dataset": "test", "document": "other.txt", "content": "查询第一名并解释依据。另一个对象的通用说明。"},
    ]
    monkeypatch.setattr(rag, "_candidates", lambda: corpus)
    monkeypatch.setattr(rag, "dense_similarities", lambda *args: None)
    context = retrieval_context(question, [{field: value, "total": 100}])
    assert context["entities"] == [{"field": field, "value": value}]
    assert rag.search(context["query"])[0]["document"] == "specific.txt"


def test_anchor_budget_and_numeric_exclusion():
    context = retrieval_context("问题", [{"n": 100, "date": "2024-01-01", "text": "x" * 81},
                                      {"a": "对象A", "b": "对象B", "c": "对象A"}], max_entities=1)
    assert context["entities"] == [{"field": "a", "value": "对象A"}]
