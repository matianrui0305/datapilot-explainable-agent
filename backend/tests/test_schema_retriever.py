from app.schema_retriever import retrieve


def test_listener_question_retrieves_customer_and_music_tables():
    result = retrieve("加拿大听众最喜欢哪种音乐？", expanded_k=8)
    tables = {item["table"] for item in result["candidates"]}
    assert "Customer" in tables
    assert "Genre" in tables or "Track" in tables
    assert result["method"].startswith("离线字符")


def test_unknown_language_expands_search_scope():
    result = retrieve("查询霁青指标")
    assert result["scope"] == "expanded"
    assert len(result["candidates"]) > 4


def test_extra_irrelevant_columns_cannot_dilute_identity_match():
    from copy import deepcopy
    from app.schema_retriever import _grams, _sparse_score
    table = {'name':'Customer', 'meaning':'客户', 'aliases':['客户','消费者'], 'columns':[]}
    expanded = deepcopy(table)
    expanded['columns'] = [{'name':f'Extra{i}', 'meaning':'无关附加说明'} for i in range(100)]
    query = _grams('加拿大客户数量是多少？')
    assert _sparse_score(query, expanded) >= _sparse_score(query, table)


def test_low_cardinality_value_alias_anchors_owning_table():
    result = retrieve('加拿大购买者的音乐类型')
    customer = next(item for item in result['candidates'] if item['table'] == 'Customer')
    assert any('加拿大=Canada' in evidence for evidence in customer['evidence'])
