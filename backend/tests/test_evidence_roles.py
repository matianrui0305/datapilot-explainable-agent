from app.evidence_roles import assess
from app import rag


def test_negative_context_is_not_positive_certification():
    result = assess('This is not certified value. 非认证值，仅供参考。')
    assert 'not_certified' in result['roles']
    assert 'certified_context' not in result['roles']
    for span in result['signals']:
        assert span['text'] == 'This is not certified value. 非认证值，仅供参考。'[span['start']:span['end']]


def test_numeric_content_cannot_receive_qualification_from_another_page():
    assert assess('Sulfur 1.7 mg/kg')['roles'] == []
    assert assess('Certified mass fraction value')['roles'] == ['certified_context']
    assert assess('标准差0.2，参考值1.7，2025修订')['status'] == 'lexical_risk_signals_only'


def test_rag_returns_risk_signals_without_changing_evidence(monkeypatch):
    item = {'dataset': 'test', 'document': 'a.md', 'page': 1, 'snippet': '参考值1.7，标准差0.2'}
    monkeypatch.setattr(rag, '_candidates', lambda: [])
    monkeypatch.setattr(rag, '_rank', lambda *args: [item])
    monkeypatch.setattr(rag, '_semantic_rerank', lambda q, rows: (rows, False))
    source = rag.search('含量是多少')[0]
    assert source['snippet'] == item['snippet']
    assert source['evidence_qualification']['roles'] == ['dispersion', 'reference_value']
