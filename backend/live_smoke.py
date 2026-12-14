"""Explicit, small paid-provider smoke check using public sample data only."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from sqlalchemy import text
from app.main import ask, AskRequest
from app.chinook import init_chinook, ChinookSession
from app.deepseek_client import settings


def run():
    config = settings()
    if not config['ready']:
        raise SystemExit('DeepSeek is not enabled/configured; do not print API keys.')
    init_chinook()
    with ChinookSession() as session:
        expected = session.execute(text('''SELECT Genre.Name AS genre, SUM(InvoiceLine.Quantity) AS quantity
        FROM Customer JOIN Invoice ON Customer.CustomerId=Invoice.CustomerId
        JOIN InvoiceLine ON Invoice.InvoiceId=InvoiceLine.InvoiceId
        JOIN Track ON InvoiceLine.TrackId=Track.TrackId
        JOIN Genre ON Track.GenreId=Genre.GenreId
        WHERE Customer.Country=:country GROUP BY Genre.GenreId, Genre.Name
        ORDER BY quantity DESC LIMIT 1'''), {'country': 'Canada'}).mappings().one()
    results = []
    questions = ['加拿大客户购买数量最多的音乐类型是什么？', '销售额的统计口径是什么？']
    for question in questions:
        try:
            response = ask(AskRequest(question=question))
            explanation = response['explanation']
            if question == questions[0]:
                values = list(explanation.get('rows', [{}])[0].values())
                passed = expected['genre'] in values and expected['quantity'] in values
                provider_used = 'DeepSeek' in explanation.get('route', '')
            else:
                passed = all(word in response['answer'] for word in ('订单', '退款'))
                provider_used = explanation.get('generation', {}).get('provider') == 'DeepSeek'
            results.append({'question': question, 'passed': passed, 'provider_used': provider_used,
                            'response': response})
        except Exception as exc:
            results.append({'question': question, 'passed': False, 'error_type': type(exc).__name__})
    report = {'generated_at': datetime.now(timezone.utc).isoformat(), 'model': config['model'],
              'scope': 'two public development smoke questions; not independent generalization accuracy',
              'expected_sql_result': dict(expected), 'results': results,
              'passed': all(item['passed'] and item.get('provider_used') for item in results)}
    target = Path(__file__).resolve().parent.parent / 'outputs/live-smoke.json'
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('model', 'scope', 'expected_sql_result', 'passed')}, ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='Explicitly allow two paid DeepSeek calls')
    args = parser.parse_args()
    if not args.run:
        parser.error('No model was called. Pass --run only when you accept provider API usage.')
    raise SystemExit(run())
