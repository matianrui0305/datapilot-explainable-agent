from direct_client import DirectClient
from app import main


def test_formula_route_validation_and_real_calculation():
    formula = next(f for f in main.formulas()['formulas'] if f['name'] == '净销售额')
    client = DirectClient()
    valid = client.post('/api/formulas/calculate', json={
        'formula_id': formula['id'], 'inputs': {'订单金额': '100', '已确认退款金额': '20'},
    })
    assert valid.status_code == 200
    assert valid.json()['result'] == '80'
    assert valid.json()['formula']['sha256'] == formula['sha256']
    assert client.post('/api/formulas/calculate', json={'formula_id': '0' * 24, 'inputs': {}}).status_code == 404
    assert client.post('/api/formulas/calculate', json={'formula_id': 'missing', 'inputs': {}}).status_code == 422
    assert client.post('/api/formulas/calculate', json={'formula_id': formula['id'], 'inputs': {}}).status_code == 422
