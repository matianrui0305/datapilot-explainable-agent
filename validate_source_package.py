"""Unpack and exercise source in a new directory, reusing installed libraries.

This checks package completeness and path independence, not fresh dependency
installation, HTTP transport, PostgreSQL, or online model availability.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
ZIP_NAME = f"DataPilot-V{VERSION.split('.')[0]}.{VERSION.split('.')[1]}-source.zip"


def main():
    source = ROOT / 'outputs' / ZIP_NAME
    destination = Path(tempfile.mkdtemp(prefix='source-check-', dir=ROOT / 'outputs'))
    with zipfile.ZipFile(source) as archive:
        if archive.testzip():
            raise RuntimeError('ZIP CRC failure')
        for member in archive.infolist():
            target = (destination / member.filename).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise RuntimeError('Unsafe ZIP path')
            name = member.filename.lower()
            if name.endswith('/.env') or name == '.env' or '/.venv/' in name or '/node_modules/' in name:
                raise RuntimeError('Sensitive or machine-specific file included')
            if '__pycache__' in name or name.endswith(('.pyc', '.db', '.sqlite', '.log')):
                raise RuntimeError('Generated artifact included: ' + member.filename)
        archive.extractall(destination)
    manifest = json.loads((destination / 'MANIFEST.json').read_text(encoding='utf-8'))
    for item in manifest['files']:
        target = destination / item['path']
        if hashlib.sha256(target.read_bytes()).hexdigest() != item['sha256']:
            raise RuntimeError('Checksum mismatch: ' + item['path'])
    environment = {**os.environ, 'DEEPSEEK_ENABLED': 'false', 'DENSE_EMBEDDING_ENABLED': 'false',
                   'DATABASE_URL': 'sqlite:///./datapilot.db',
                   'DATAPILOT_CONVERSATION_PATH': str(destination / 'backend/data/user/conversations.json'),
                   'DATAPILOT_TERMINOLOGY_PATH': str(destination / 'backend/data/user/terminology.json')}
    command = [sys.executable, 'evaluate.py', '--transport', 'direct']
    completed = subprocess.run(command, cwd=destination / 'backend', env=environment, capture_output=True)
    report = {'source_zip': str(source), 'sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
              'unpacked_at': str(destination), 'verified_files': len(manifest['files']),
              'return_code': completed.returncode,
              'scope': 'fresh extraction using existing interpreter and libraries; no fresh install or HTTP',
              'stdout': completed.stdout.decode('utf-8', errors='replace'),
              'stderr': completed.stderr.decode('utf-8', errors='replace')}
    (ROOT / 'outputs/source-package-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if completed.returncode:
        raise SystemExit(completed.returncode)


if __name__ == '__main__':
    main()
