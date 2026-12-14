from app import rag
from app.rag import _chunks, _rank, _semantic_rerank, search


def test_offline_answer_never_invents_known_question_definition():
    answer = rag.compose_answer('retrieval-augmented generation 和 self-memory 的关系？', [{'snippet':'当前证据只谈数据库备份。'}])
    assert answer == '检索原文（未生成综合回答）：当前证据只谈数据库备份。'
    assert rag.compose_answer('任意问题', []) == '没有可用的检索证据。'


def test_long_document_is_split_into_bounded_overlapping_chunks():
    text = "第一段。" * 180 + "唯一证据位于末尾。" * 30
    chunks = _chunks(text, target_chars=300, overlap_chars=50)
    assert len(chunks) > 2
    assert all(len(chunk) <= 600 for chunk in chunks)
    assert any("唯一证据" in chunk for chunk in chunks)


def test_bm25_prefers_more_specific_candidate():
    candidates = [
        {"dataset": "test", "document": "generic", "content": "销售统计说明"},
        {"dataset": "test", "document": "specific", "content": "销售额统计口径与订单确认日期说明"},
    ]
    ranked = _rank("销售额的统计口径是什么？", candidates)
    assert ranked[0]["document"] == "specific"


def test_search_exposes_rank_chunk_and_retrieval_method():
    sources = search("销售额的统计口径是什么？", limit=2)
    assert sources[0]["rank"] == 1
    assert sources[0]["chunk"] >= 1
    assert sources[0]["retrieval_method"].startswith("BM25")
    assert 0 <= sources[0]["vector_score"] <= 1
    assert sources[0]["bm25_score"] > 0
    assert sources[0]["hybrid_score"] >= sources[0]["bm25_score"]
    identities = {(source["dataset"], source["document"], source.get("page")) for source in sources}
    assert len(identities) == len(sources)


def test_dense_second_stage_can_rerank_sparse_shortlist(monkeypatch):
    ranked = [
        {"document": "literal", "snippet": "字面命中", "hybrid_score": 10.0},
        {"document": "semantic", "snippet": "语义相同", "hybrid_score": 9.5},
    ]
    monkeypatch.setattr(rag, "dense_similarities", lambda question, texts: [0.05, 0.99])
    result, used = _semantic_rerank("用户问题", ranked)
    assert used is True
    assert result[0]["document"] == "semantic"
    assert result[0]["dense_score"] == 0.99


def test_adjacent_chunks_are_added_to_hit_context():
    candidates = [
        {'source_id': 'a', 'page': 1, 'chunk': 1, 'content': 'RAG 使用检索到的外部记忆帮助生成。'},
        {'source_id': 'a', 'page': 1, 'chunk': 2, 'content': 'Self-Memory 由模型输出迭代产生。'},
        {'source_id': 'a', 'page': 1, 'chunk': 3, 'content': '二者共同改善生成。'},
    ]
    item = {'source_id': 'a', 'page': 1, 'chunk': 2, 'snippet': 'Self-Memory'}
    expanded = rag._expand_neighbor_context(item, candidates)
    assert expanded['neighbor_chunks'] == [1, 2, 3]
    assert 'RAG' in expanded['snippet'] and '共同改善' in expanded['snippet']


def test_weak_top_k_fill_is_rejected():
    best = {'hybrid_score': 5, 'lexical_hits': 1, 'dense_score': 0.25, 'exact_bonus': 0}
    assert rag._passes_relevance(best, best, 0) is False
    strong = {'hybrid_score': 4, 'lexical_hits': 2, 'dense_score': 0.2, 'exact_bonus': 0}
    assert rag._passes_relevance(strong, strong, 0) is True
