import pytest
from app import open_nl2sql as planner
from app.deepseek_client import DeepSeekError
from app.sql_guard import UnsafeSqlError


def test_binding_repair_revalidates_without_executing(monkeypatch):
    responses = iter([
        {'action':'query','sql':'SELECT COUNT(*) FROM Track WHERE UnitPrice>:price','params':{'threshold':1},'used_tables':['Track'],'used_fields':['Track.UnitPrice']},
        {'sql':'SELECT COUNT(*) FROM Track WHERE UnitPrice>:price','params':{'price':1},'used_tables':['Track'],'used_fields':['Track.UnitPrice'],'repair_reason':'绑定名称一致'},
    ])
    monkeypatch.setattr(planner, 'complete_json', lambda *a, **kw:next(responses))
    result, _ = planner.generate('曲目单价大于1美元的曲目数量')
    assert result['params'] == {'price':1}
    assert result['_repair_used'] is True


def test_repair_cannot_introduce_write_operation(monkeypatch):
    responses = iter([
        {'action':'query','sql':'SELECT COUNT(*) FROM Track WHERE UnitPrice>:price','params':{},'used_tables':['Track'],'used_fields':[]},
        {'sql':'DELETE FROM Track','params':{},'used_tables':['Track'],'used_fields':[]},
    ])
    monkeypatch.setattr(planner, 'complete_json', lambda *a, **kw:next(responses))
    with pytest.raises(UnsafeSqlError):
        planner.generate('曲目数量')


def test_execution_cannot_consume_second_repair(monkeypatch):
    monkeypatch.setattr(planner,'complete_json',lambda *a,**kw:pytest.fail('second repair is forbidden'))
    class Session:
        def execute(self,*a,**kw):
            raise RuntimeError('execution failure')
    with pytest.raises(DeepSeekError,match='一次'):
        planner.execute(Session(),{'sql':'SELECT COUNT(*) FROM Track','params':{},'_repair_used':True})
