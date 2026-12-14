"""Owned-process localhost deployment smoke; no online model calls.

Uses a fresh port and temporary session path; never terminates user servers.
Unlike TestClient, requests travel to an independent Uvicorn process.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import httpx


def main():
    root = Path(__file__).resolve().parent
    output = root.parent / 'outputs'
    output.mkdir(exist_ok=True)
    checks = []
    with tempfile.TemporaryDirectory(prefix='live-http-', dir=output) as scratch:
        environment = {**os.environ, 'DEEPSEEK_ENABLED': 'false', 'DENSE_EMBEDDING_ENABLED': 'false',
                       'DATAPILOT_CONVERSATION_PATH': str(Path(scratch) / 'conversations.json')}
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        address = f'http://127.0.0.1:{port}'
        log_path = output / 'live-http-server.log'
        with log_path.open('w', encoding='utf-8') as log:
            process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', str(port)],
                                       cwd=root, env=environment, stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            try:
                with httpx.Client(trust_env=False, timeout=1) as client:
                    deadline = time.monotonic() + 15
                    while True:
                        if process.poll() is not None:
                            raise RuntimeError('Owned Uvicorn exited; see live-http-server.log')
                        try:
                            if client.get(address + '/health').json() == {'status': 'ok'}:
                                break
                        except (httpx.HTTPError, ValueError):
                            pass
                        if time.monotonic() >= deadline:
                            raise RuntimeError('Independent localhost HTTP health request timed out')
                        time.sleep(0.2)
                    checks.append({'name': 'independent_health', 'passed': True})
                    for question, expected in [('客户数量是多少？', '59'), ('销售额的统计口径是什么？', '退款')]:
                        response = client.post(address + '/api/ask', json={'question': question})
                        checks.append({'name': question, 'passed': response.status_code == 200 and expected in response.json().get('answer', ''), 'status': response.status_code})
                    cors = client.options(address + '/api/ask', headers={'Origin': 'http://localhost:5173', 'Access-Control-Request-Method': 'POST', 'Access-Control-Request-Headers': 'content-type'})
                    checks.append({'name': 'frontend_cors_preflight', 'passed': cors.status_code == 200 and cors.headers.get('access-control-allow-origin') == 'http://localhost:5173'})
                    formulas = client.get(address + '/api/formulas').json()['formulas']
                    chosen = next(item for item in formulas if item['name'] == '净销售额' and item['document'] == 'operating_formulas.md')
                    workflow = client.post(address + '/api/workflows/sql-formula', json={
                        'formula_id': chosen['id'], 'bindings': {'订单金额':'gross_sales','已确认退款金额':'confirmed_refunds'},
                        'year':2024, 'region':'华东'})
                    computed = workflow.json()
                    from decimal import Decimal
                    correct = workflow.status_code == 200 and Decimal(computed['result']) == Decimal(computed['inputs']['订单金额']) - Decimal(computed['inputs']['已确认退款金额'])
                    checks.append({'name':'independent_sql_document_formula', 'passed':correct, 'status':workflow.status_code,
                                   'result':computed.get('result'), 'source':computed.get('source'),
                                   'scope':'Checks formula arithmetic and binding; no fixed assumption about user database totals.'})
                    from app.chinook import ChinookSession
                    from sqlalchemy import text
                    with ChinookSession() as source:
                        amounts = list(source.execute(text('SELECT Total FROM Invoice')).scalars())
                    average = sum(amounts) / len(amounts)
                    expected_count = sum(value > average for value in amounts)
                    comparison = client.post(address + '/api/ask', json={'question':'订单金额高于平均订单金额的订单有多少？'})
                    details = comparison.json().get('explanation', {})
                    checks.append({'name':'independent_nested_comparison', 'passed':comparison.status_code == 200 and details.get('rows') == [{'value':expected_count}],
                                   'expected_count':expected_count, 'status':comparison.status_code})
                    def request(_):
                        started = time.perf_counter()
                        response = client.post(address + '/api/ask', json={'question': '客户数量是多少？'})
                        return {'passed': response.status_code == 200 and '59' in response.json().get('answer', ''), 'latency_ms': round((time.perf_counter() - started) * 1000, 2)}
                    with ThreadPoolExecutor(max_workers=4) as pool:
                        samples = list(pool.map(request, range(20)))
                    checks.append({'name': 'independent_http_concurrency', 'passed': all(item['passed'] for item in samples), 'workers': 4, 'requests': samples})
            except Exception as exc:
                checks.append({'name': 'deployment_smoke', 'passed': False, 'error': f'{type(exc).__name__}: {exc}'})
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
    report = {'generated_at': datetime.now(timezone.utc).isoformat(), 'transport': 'independent_process_http',
              'passed': bool(checks) and all(item['passed'] for item in checks), 'checks': checks,
              'limitations': 'Loopback CPU baseline; excludes browser rendering, online generation and production load.'}
    (output / 'live-http-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
