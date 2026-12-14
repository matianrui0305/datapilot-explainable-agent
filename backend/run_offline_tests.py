"""Select socket-free tests without dropping pure tests in mixed API modules.

This is a conservative source-level selector, not a replacement for full pytest.
Any top-level helper containing TestClient makes that module ineligible except
for test functions that do not call helpers; currently API clients are inline.
"""
import ast
import os
from pathlib import Path
import subprocess
import sys
import uuid


def select_tests(root):
    selected, skipped = [], []
    for path in sorted((root / 'tests').glob('test_*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8-sig'))
        functions = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        unsafe = {n.name for n in functions if any(isinstance(node, ast.Name) and node.id == 'TestClient' for node in ast.walk(n))}
        while True:
            expanded = unsafe | {n.name for n in functions if any(isinstance(node, ast.Name) and node.id in unsafe for node in ast.walk(n))}
            if expanded == unsafe:
                break
            unsafe = expanded
        for function in functions:
            if function.name.startswith('test_'):
                identifier = str(path.relative_to(root)) + '::' + function.name
                (skipped if function.name in unsafe else selected).append(identifier)
    return selected, skipped


if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    selected, skipped = select_tests(root)
    print(f'Offline selection: {len(selected)} functions; {len(skipped)} HTTP functions omitted.', flush=True)
    environment = {**os.environ, 'DEEPSEEK_ENABLED': 'false', 'DENSE_EMBEDDING_ENABLED': 'false'}
    # CI/Codex sandboxes may mount the project sources read-only while still
    # allowing tests to run.  Let callers redirect only generated reports;
    # this never changes application data or test semantics.
    output = Path(os.environ.get('DATAPILOT_TEST_REPORT_DIR', root.parent / 'outputs'))
    output.mkdir(exist_ok=True)
    temp_root = Path(os.environ.get('DATAPILOT_TEST_TEMP_DIR', root))
    temp_root.mkdir(parents=True, exist_ok=True)
    code = subprocess.call([sys.executable, '-m', 'pytest', *selected, '-q', '-p', 'no:cacheprovider',
                            '--junitxml=' + str(output / 'offline-tests.xml'),
                            '--basetemp=' + str(temp_root / ('test-tmp-' + uuid.uuid4().hex))], cwd=root, env=environment)
    raise SystemExit(code)
