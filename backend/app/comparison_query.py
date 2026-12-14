"""Trusted modular comparison templates; not arbitrary nested model SQL."""
import re
from sqlalchemy import text
from .sql_guard import validate_readonly_sql

PATTERNS = {
    'above_average_invoices': r'(?:音乐商店)?订单金额(?:高于|超过|大于)平均订单金额的订单(?:有哪些|有多少|数量是多少)?',
    'above_average_customers': r'(?:音乐商店)?消费总额(?:高于|超过|大于)客户平均消费总额的客户(?:有哪些|有多少|数量是多少)?',
}
QUERIES = {
    'above_average_invoices': {
        'sql': 'SELECT InvoiceId AS invoice_id, CustomerId AS customer_id, Total AS amount FROM Invoice WHERE Total > (SELECT AVG(Total) FROM Invoice) ORDER BY Total DESC, InvoiceId',
        'threshold_sql': 'SELECT AVG(Total) AS threshold FROM Invoice',
        'value_field': 'amount', 'label': '订单',
        'assumptions': ['范围为Chinook全部历史订单，比较采用严格大于，不含等于平均值的记录。'],
    },
    'above_average_customers': {
        'sql': 'SELECT c.CustomerId AS customer_id, c.FirstName || :space || c.LastName AS customer, SUM(i.Total) AS total FROM Customer c JOIN Invoice i ON c.CustomerId = i.CustomerId GROUP BY c.CustomerId, c.FirstName, c.LastName HAVING SUM(i.Total) > (SELECT AVG(customer_total) FROM (SELECT SUM(Total) AS customer_total FROM Invoice GROUP BY CustomerId) customer_totals) ORDER BY total DESC, c.CustomerId',
        'threshold_sql': 'SELECT AVG(customer_total) AS threshold FROM (SELECT SUM(Total) AS customer_total FROM Invoice GROUP BY CustomerId) customer_totals',
        'value_field': 'total', 'label': '客户',
        'assumptions': ['范围为Chinook全部历史记录；平均值按有订单客户的累计消费计算，无订单客户不进入分母。', '比较采用严格大于，不含等于平均值的客户。'],
    },
}


def recognize(question: str) -> dict | None:
    normalized = re.sub(r'[\s？?。！!]', '', question)
    for intent, pattern in PATTERNS.items():
        if re.fullmatch(pattern, normalized):
            return {'intent':intent, 'operation':'above_average',
                    'output':'count' if '多少' in normalized or '数量' in normalized else 'details'}
    return None


def execute(session, request: dict) -> dict:
    spec = QUERIES[request['intent']]
    base = spec['sql']
    count_sql = 'SELECT COUNT(*) AS value FROM (' + base + ') matched'
    query = count_sql if request['output'] == 'count' else base + ' LIMIT 101'
    params = {'space':' '} if ':space' in query else {}
    for statement in (query, spec['threshold_sql']):
        validate_readonly_sql(statement)
        session.execute(text('EXPLAIN QUERY PLAN ' + statement), params if ':space' in statement else {})
    threshold = session.execute(text(spec['threshold_sql'])).scalar_one()
    rows = [dict(row) for row in session.execute(text(query), params).mappings()]
    truncated = request['output'] == 'details' and len(rows) > 100
    rows = rows[:100]
    if request['output'] == 'count':
        answer = f"符合条件的{spec['label']}数量为 {rows[0]['value']}。"
    else:
        answer = f"找到{'至少' if truncated else ''} {len(rows)} 条高于平均值的{spec['label']}记录，平均值为 {threshold:.4f}。" if threshold is not None else '该数据范围没有可比较的记录。'
        if truncated:
            answer += '结果超过100条，仅展示前100条，不能将展示条数当成完整数量。'
    return {'answer':answer, 'rows':rows, 'sql':query, 'params':params,
            'threshold':threshold, 'threshold_sql':spec['threshold_sql'], 'truncated':truncated,
            'intent':request['intent'], 'assumptions':spec['assumptions'],
            'sql_validation':{'status':'passed','read_only':True,'template':'trusted_nested_comparison','explain':True},
            'scope':'受控嵌套查询模板，不是开放式嵌套SQL生成。'}
