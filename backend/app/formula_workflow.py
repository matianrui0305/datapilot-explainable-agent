"""Bounded SQL-to-document-formula workflow with explicit parameter bindings.

The catalog supplies the equation, never a model. Users confirm which database
metric supplies each parameter. One aggregate query uses a consistent scope.
"""
from sqlalchemy import text
from decimal import Decimal, InvalidOperation
from .document_formula import calculate, parse, FormulaError
from .nl2sql import prepare_sql

METRICS = {
    'gross_sales': {'label': '已确认订单金额', 'expression': 'SUM(amount)', 'unit': '人民币元'},
    'confirmed_refunds': {'label': '已确认退款金额', 'expression': 'SUM(refunded)', 'unit': '人民币元'},
    'net_sales': {'label': '净销售额', 'expression': 'SUM(amount - refunded)', 'unit': '人民币元'},
}
REGIONS = {'华东', '华南', '华北'}


def run(session, formula: dict, bindings: dict[str, str], manual_inputs: dict,
        year: int, region: str | None = None) -> dict:
    if type(year) is not int or year != 2024:
        raise FormulaError('经营测试库目前只有2024年，不能把其他年份当作该年度。')
    if region is not None and region not in REGIONS:
        raise FormulaError('区域须为华东、华南或华北。')
    required = set(formula['parameters'])
    if set(bindings) & set(manual_inputs) or set(bindings) | set(manual_inputs) != required:
        raise FormulaError('每个公式参数必须且只能有一个来源：数据库指标或手工确认值。')
    if not bindings or any(metric not in METRICS for metric in bindings.values()):
        raise FormulaError('必须选择至少一个白名单数据库指标，禁止提交SQL片段。')
    # Parse before querying; dummy values could falsely reject valid denominators.
    _, _, names = parse(formula['expression'])
    if set(names) != required:
        raise FormulaError('公式参数目录与原文不一致。')
    for value in manual_inputs.values():
        if type(value) not in (str, int, float) or len(str(value)) > 64:
            raise FormulaError('手工参数必须为范围内有限数值。')
        try:
            number = Decimal(str(value))
        except InvalidOperation as exc:
            raise FormulaError('手工参数必须为有限数值。') from exc
        if not number.is_finite() or abs(number) > Decimal('1e18'):
            raise FormulaError('手工参数必须为范围内有限数值。')
    metrics = sorted(set(bindings.values()))
    projection = ', '.join(f'{METRICS[key]["expression"]} AS {key}' for key in metrics)
    sql = 'SELECT COUNT(*) AS source_rows, ' + projection + " FROM sales_records WHERE strftime('%Y', order_date) = :year"
    params = {'year': str(year)}
    if region:
        sql += ' AND region = :region'
        params['region'] = region
    prepared, validation = prepare_sql(sql, session.bind.dialect.name)
    row = dict(session.execute(text(prepared), params).mappings().one())
    if not row['source_rows']:
        raise FormulaError('该范围没有记录，不能把缺失数据自动当成零。')
    inputs = {**manual_inputs, **{name: row[metric] for name, metric in bindings.items()}}
    computed = calculate(formula, inputs)
    return {**computed, 'workflow': 'sql_to_document_formula',
            'scope': {'year': year, 'region': region or '全部区域'},
            'source': '团队构造经营测试库；非真实企业数据',
            'sql': prepared, 'params': params, 'sql_validation': validation,
            'database_result': row,
            'parameter_sources': {name: {'metric': metric, 'label': METRICS[metric]['label'],
                                        'unit': METRICS[metric]['unit'], 'value': str(row[metric]),
                                        'binding': 'user_confirmed'} for name, metric in bindings.items()},
            'steps': [{'tool': 'document_formula', 'source': formula['document'], 'page': formula['page'], 'sha256': formula['sha256']},
                      {'tool': 'readonly_sql', 'source_rows': row['source_rows']},
                      {'tool': 'parameter_binding', 'parameters': sorted(bindings)},
                      {'tool': 'bounded_decimal_calculation', 'result': computed['result']}],
            'explanation': '按当前原文公式与用户确认的指标映射计算；未自动推断单位，使用前须核对原文。'}
