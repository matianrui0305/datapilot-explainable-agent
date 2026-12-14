from app.terminology import TerminologyRegistry, admin_token_valid


def test_user_suggestion_cannot_overwrite_approved_term(tmp_path, monkeypatch):
    registry = TerminologyRegistry()
    monkeypatch.setattr(registry, '_path', tmp_path / 'terms.json')
    item = registry.suggest('试听用户', ['Customer'], '开发样例')
    approved = registry.review(item['id'], 'approved', 'Customer', 'admin')
    suggested_again = registry.suggest('试听用户', ['Track'], '不同映射')
    assert suggested_again['id'] == approved['id']
    assert suggested_again['status'] == 'approved'
    assert suggested_again['target'] == 'Customer'


def test_admin_token_is_exact_and_unicode_safe(monkeypatch):
    monkeypatch.setenv('DATAPILOT_ADMIN_TOKEN', '测试-token')
    assert admin_token_valid('测试-token')
    assert not admin_token_valid('测试')
    assert not admin_token_valid(None)
