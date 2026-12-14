from app.clarification_policy import default_time_assumption, required_clarification
from app.semantic_contract import catalog, relevant
from app import ingest, rag, semantic_contract


def test_local_business_definition_becomes_auditable_contract():
    contracts = catalog()
    contract = next(item for item in contracts if item['canonical_name'] == '销售额')
    assert '净销售额' in contract['aliases']
    assert contract['formula'] == '订单金额 - 已确认退款金额'
    assert contract['formula_source']['document'] == 'metric_definition.md'
    assert contract['time_basis'] == '订单确认日期'
    assert contract['unit'] == '人民币元'
    assert contract['default_time_scope']
    assert len(contract['sha256']) == 64
    assert relevant('销售额是多少？')[0]['id'] == contract['id']


def test_preference_ambiguity_is_program_controlled():
    clarification = required_clarification('加拿大客户最喜欢哪种音乐？', catalog())
    assert clarification['slot'] == 'preference_metric'
    assert {item['label'] for item in clarification['options']} == {'购买数量', '消费金额', '购买客户人数'}
    dimension = required_clarification('加拿大客户最喜欢哪种音乐，按购买数量', catalog())
    assert dimension['slot'] == 'preference_dimension'
    assert {item['label'] for item in dimension['options']} == {
        '按音乐类型', '按具体曲目', '按艺术家', '按专辑'
    }
    assert required_clarification('加拿大客户最喜欢哪种音乐类型，按购买数量', catalog()) is None


def test_growth_missing_slots_work_without_model():
    clarification = required_clarification('增长率是多少？', catalog())
    assert clarification['missing'] == ['指标', '基期', '本期']
    assert required_clarification('2023 到 2024 年销售额增长率是多少？', catalog()) is None


def test_default_time_scope_is_explicit():
    assert '全部历史记录' in default_time_assumption('加拿大销售额是多少？', 'Chinook')
    assert default_time_assumption('加拿大 2024 年销售额是多少？', 'Chinook') is None


def test_similar_preference_phrasings_share_one_policy():
    for question in ('哪种音乐最受欢迎？', '客户偏好哪种流派？', '最好卖的专辑是什么？'):
        assert required_clarification(question, catalog())['slot'] == 'preference_metric'


def test_unseen_preference_slang_uses_contrastive_local_semantics(monkeypatch):
    monkeypatch.setattr('app.clarification_policy.similarities',
                        lambda question, prototypes: [0.51, 0.42, 0.40, 0.50, 0.45,
                                                      0.22, 0.31, 0.27, 0.30, 0.35])
    assert required_clarification('加拿大听众心头好是哪类歌？', catalog())['slot'] == 'preference_metric'


def test_contrastive_semantics_does_not_confuse_numeric_superlative(monkeypatch):
    monkeypatch.setattr('app.clarification_policy.similarities',
                        lambda question, prototypes: [0.52, 0.56, 0.52, 0.55, 0.53,
                                                      0.44, 0.86, 0.50, 0.48, 0.60])
    result = required_clarification('哪个客户购买金额最高？', catalog())
    assert result is None or result['slot'] != 'preference_metric'


def test_generic_slot_gates_cover_unseen_questions():
    assert required_clarification('数量是多少？', catalog())['slot'] == 'count_entity'
    assert required_clarification('给我做一个排名', catalog())['slot'] == 'ranking_metric'
    assert required_clarification('销售额排名', catalog())['slot'] == 'ranking_dimension'
    assert required_clarification('这批业务流水是多少？', catalog())['slot'] == 'financial_metric'
    assert required_clarification('退款金额是多少？', catalog()) is None


def test_uploaded_document_requires_explicit_contract_opt_in(tmp_path, monkeypatch):
    docs = tmp_path / 'builtin'
    uploads = tmp_path / 'uploads'
    docs.mkdir()
    monkeypatch.setattr(semantic_contract, 'DOCS_DIR', docs)
    monkeypatch.setattr(rag, 'UPLOAD_DIR', uploads)
    monkeypatch.setattr(ingest, 'UPLOAD_DIR', uploads)
    monkeypatch.setattr(semantic_contract, 'formula_catalog', lambda: [])

    content = '业务利润定义为已确认收入减去已确认成本。'.encode('utf-8')
    document = ingest.extract('利润口径.md', content)
    document['semantic_contract_enabled'] = False
    ingest.persist(document, content)
    assert semantic_contract.catalog() == []

    document['semantic_contract_enabled'] = True
    ingest.persist(document, content)
    contracts = semantic_contract.catalog()
    assert contracts[0]['canonical_name'] == '业务利润'
    assert contracts[0]['trust'] == 'local_operator_confirmed_business_document'
    semantic_contract.catalog.cache_clear()


def test_conflicting_trusted_documents_require_explicit_source_selection(tmp_path, monkeypatch):
    docs = tmp_path / 'builtin'
    uploads = tmp_path / 'uploads'
    docs.mkdir()
    uploads.mkdir()
    (docs / '财务口径A.md').write_text('销售额定义为全部已确认订单金额。', encoding='utf-8')
    (docs / '财务口径B.md').write_text('销售额定义为已确认订单金额减去已确认退款金额。', encoding='utf-8')
    monkeypatch.setattr(semantic_contract, 'DOCS_DIR', docs)
    monkeypatch.setattr(rag, 'UPLOAD_DIR', uploads)
    monkeypatch.setattr(ingest, 'UPLOAD_DIR', uploads)
    monkeypatch.setattr(semantic_contract, 'formula_catalog', lambda: [])
    semantic_contract.catalog.cache_clear()
    contracts = semantic_contract.catalog()

    clarification = required_clarification('销售额是多少？', contracts)
    assert clarification['slot'] == 'semantic_contract_source'
    assert len(clarification['options']) == 2
    assert required_clarification('销售额是多少？采用 财务口径A.md', contracts) is None
    selected = semantic_contract.matching('销售额是多少？采用 财务口径A.md', contracts)
    assert [item['document'] for item in selected] == ['财务口径A.md']
    semantic_contract.catalog.cache_clear()

