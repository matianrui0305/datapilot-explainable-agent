"""Expanded public development cases with SQL execution oracles.

Explicit --run allows up to eight online query planning calls (and the existing
single repair per execution failure). Never a blinded or independent benchmark.
"""
import argparse
import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import text
from app.chinook import init_chinook, ChinookSession
from app.deepseek_client import settings
from app.open_nl2sql import generate, execute


CASES = [
    ('加拿大实际购买过的客户有多少人？只返回人数。', 'SELECT COUNT(DISTINCT Customer.CustomerId) FROM Customer JOIN Invoice ON Customer.CustomerId=Invoice.CustomerId WHERE Customer.Country=:country', {'country':'Canada'}),
    ('德国客户的订单金额总和是多少？只返回金额，不按客户分组。', 'SELECT SUM(Invoice.Total) FROM Customer JOIN Invoice ON Customer.CustomerId=Invoice.CustomerId WHERE Customer.Country=:country', {'country':'Germany'}),
    ('曲目单价大于1美元的曲目有多少首？只返回数量。', 'SELECT COUNT(*) FROM Track WHERE UnitPrice>:price', {'price':1}),
    ('音乐类型为Jazz的曲目平均时长是多少毫秒？只返回平均时长。', 'SELECT AVG(Track.Milliseconds) FROM Track JOIN Genre ON Track.GenreId=Genre.GenreId WHERE Genre.Name=:genre', {'genre':'Jazz'}),
    ('按购买曲目数量统计加拿大客户最常购买的前三种音乐类型，返回类型名称与数量。', 'SELECT Genre.Name, SUM(InvoiceLine.Quantity) FROM Customer JOIN Invoice ON Customer.CustomerId=Invoice.CustomerId JOIN InvoiceLine ON Invoice.InvoiceId=InvoiceLine.InvoiceId JOIN Track ON InvoiceLine.TrackId=Track.TrackId JOIN Genre ON Track.GenreId=Genre.GenreId WHERE Customer.Country=:country GROUP BY Genre.GenreId, Genre.Name ORDER BY SUM(InvoiceLine.Quantity) DESC, Genre.Name LIMIT 3', {'country':'Canada'}),
    ('美国客户2013年的订单销售额总和是多少？只返回金额，按订单日期统计。', "SELECT SUM(Invoice.Total) FROM Customer JOIN Invoice ON Customer.CustomerId=Invoice.CustomerId WHERE Customer.Country=:country AND strftime('%Y',Invoice.InvoiceDate)=:year", {'country':'USA','year':'2013'}),
    ('每个国家的客户数量是多少？只返回国家和人数，国家名称升序排列。', 'SELECT Country, COUNT(*) FROM Customer GROUP BY Country ORDER BY Country', {}),
    ('名称为AC/DC的艺术家有多少张专辑？只返回数量。', 'SELECT COUNT(*) FROM Artist JOIN Album ON Artist.ArtistId=Album.ArtistId WHERE Artist.Name=:artist', {'artist':'AC/DC'}),
]


def equivalent(actual, expected):
    if len(actual) != len(expected):
        return False
    for first, second in zip(actual, expected):
        if len(first) != len(second):
            return False
        for a, b in zip(first, second):
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                if not math.isfinite(a) or not math.isfinite(b) or not math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-4):
                    return False
            elif a != b:
                return False
    return True


def run(limit):
    config = settings()
    if not config['ready']:
        raise SystemExit('Online provider is not ready; credentials are never printed.')
    init_chinook()
    results = []
    with ChinookSession() as session:
        for question, sql, params in CASES[:limit]:
            expected = [list(row) for row in session.execute(text(sql), params).all()]
            item = {'question':question, 'oracle_sql':sql, 'oracle_params':params, 'expected_rows':expected}
            try:
                plan, retrieval = generate(question)
                item.update({'action':plan.get('action'), 'candidate_tables':[entry['table'] for entry in retrieval['candidates']]})
                if plan.get('action') == 'query':
                    rows, validation = execute(session, plan)
                    actual = [list(row.values()) for row in rows]
                    item.update({'actual_rows':actual, 'sql':plan['sql'], 'params':plan['params'], 'validation':validation, 'passed':equivalent(actual, expected)})
                else:
                    item['passed'] = False
            except Exception as exc:
                item.update({'passed':False, 'error_type':type(exc).__name__, 'error':str(exc)[:500]})
            results.append(item)
            print(f"{len(results)}/{limit}: {item['passed']}", flush=True)
    report = {'generated_at':datetime.now(timezone.utc).isoformat(), 'model':config['model'],
              'scope':'Expanded authored public development cases; ordered row execution comparison, no blinded generalization claim.',
              'passed':sum(item['passed'] for item in results), 'total':len(results), 'results':results}
    output = Path(__file__).resolve().parent.parent / 'outputs/open-model-evaluation.json'
    if output.exists():
        backup = output.with_name(f'open-model-evaluation-history-{uuid.uuid4().hex[:8]}.json')
        backup.write_bytes(output.read_bytes())
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key:report[key] for key in ('passed','total','model','scope')}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--max-cases', type=int, choices=range(1,9), default=8)
    args = parser.parse_args()
    if not args.run:
        parser.error('No calls performed; --run explicitly enables paid-provider evaluation.')
    run(args.max_cases)
