"""Build the DataPilot V1.0 competition source package.

The script is deterministic, excludes secrets/generated artifacts, and refuses to
produce a ZIP that does not satisfy the competition's source-code requirements.
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
OUTPUT = ROOT / "outputs" / f"DataPilot-V1.0-submission-2026-10-19.zip"
FIXED_DATE = (2026, 10, 19, 0, 0, 0)

# 比赛要求「可执行 Demo 的快速启动脚本」。随包提供已构建的前端，
# 评委机器只需 Python，不需要 Node.js。
INCLUDE_DIST = "frontend/dist"
# Scholarship copy: credentials must never be included.
INCLUDE_ENV_FILE = False

REQUIRED_FILES = (
    "README.md",
    "交付说明.md",
    "VERSION",
    "CHANGELOG.md",
    "ARCHITECTURE.md",
    "docker-compose.yml",
    "setup.ps1",
    "start.ps1",
    "start-datapilot.ps1",
    "stop-datapilot.ps1",
    "停止DataPilot.bat",
    "configure-deepseek.ps1",
    "configure-deepseek.bat",
    "demo/demo-prepare.ps1",
    "demo/demo-prepare.bat",
    "demo/demo_selfcheck.py",
    "benchmarks/build_scaled_db.py",
    "benchmarks/bench_scaling.py",
    "benchmarks/verify_middle_tasks.py",
    "serve.py",
    "启动DataPilot.bat",
    "一键启动DataPilot.bat",
    "verify.ps1",
    "verify_basic.ps1",
    "verify_offline.ps1",
    "package_submission.py",
    "validate_source_package.py",
    "backend/.env.example",
    "backend/Dockerfile",
    "backend/requirements.txt",
    "backend/requirements-optional.txt",
    "backend/download_chinook.py",
    "backend/download_ohr_sample.py",
    "backend/download_models.py",
    "backend/evaluate.py",
    "backend/direct_client.py",
    "backend/run_offline_tests.py",
    "backend/live_smoke.py",
    "backend/leader_real_api_probe.py",
    "backend/semantic_live_probe.py",
    "backend/evaluate_open_model.py",
    "backend/benchmark_ocr_smoke.py",
    "backend/verify_live_http.py",
    "backend/evaluate_schema.py",
    "backend/benchmark_scale.py",
    "backend/benchmark_rag_scale.py",
    "backend/ocr_quality.py",
    "backend/benchmark_concurrency.py",
    "backend/data/Chinook_Sqlite.sql",
    "backend/data/Chinook_LICENSE.md",
    "backend/data/schema_reference.sql",
    "frontend/Dockerfile",
    "frontend/.env.example",
    "frontend/index.html",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/pnpm-lock.yaml",
    "frontend/vite.config.js",
    "frontend/build.mjs",
    "outputs/evaluation.json",
    "outputs/schema-evaluation.json",
    "outputs/scale-benchmark.json",
    "outputs/concurrency-benchmark.json",
    "outputs/rag-scale.json",
    "outputs/ocr-quality.json",
    "outputs/live-smoke.json",
    "outputs/ocr-smoke.json",
    "outputs/live-http-validation.json",
    "outputs/open-model-evaluation.json",
    "outputs/leader-real-api-results.json",
    "outputs/semantic-live-results.json",
    "outputs/scanned-table-e2e.json",
    "outputs/coverage-http-run-20261018.json",
)

INCLUDE_TREES = (
    "backend/app",
    "backend/tests",
    "backend/evaluation",
    "backend/data/documents",
    "backend/data/ohr_bench",
    "frontend/src",
    "frontend/tests",
)

DOCS = (
    "docs/ARCHITECTURE.md",
    "docs/BASIC_ACCEPTANCE.md",
    "docs/COMPETITION_COVERAGE_TEST_CASES.md",
    "docs/MODEL_WEIGHTS.md",
    "docs/TEST_RUN_REPORT_2026-10-18.md",
)

FORBIDDEN_PARTS = {"secrets", 
    "__pycache__",
    ".venv",
    "node_modules",
    "dist",
    ".pytest_cache",
    ".npm-cache",
    ".git",
}
FORBIDDEN_SUFFIXES = {".pyc", ".pyo", ".db", ".sqlite", ".sqlite3", ".log", ".pid"}
PINNED_REQUIREMENT = re.compile(r"^[A-Za-z0-9_.\-\[\]]+==[^\s#]+")


def iter_tree(relative: str):
    base = ROOT / relative
    if not base.is_dir():
        raise FileNotFoundError(f"Required submission directory missing: {relative}")
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        parts = set(path.relative_to(ROOT).parts)
        if parts & FORBIDDEN_PARTS:
            continue
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            continue
        if path.name == ".env" or (path.name.startswith(".env.") and path.name != ".env.example"):
            continue
        yield path


def iter_dist() -> list[Path]:
    """预构建前端产物：评委机器无需 Node.js 即可启动。"""
    base = ROOT / INCLUDE_DIST
    if not base.is_dir():
        raise FileNotFoundError(
            "frontend/dist missing. Run `node build.mjs` in frontend/ before packaging."
        )
    return sorted(path for path in base.rglob("*") if path.is_file())


def collect() -> list[Path]:
    files: list[Path] = []
    for name in REQUIRED_FILES + DOCS:
        path = ROOT / name
        if not path.is_file():
            raise FileNotFoundError(f"Required submission file missing: {name}")
        files.append(path)
    for tree in INCLUDE_TREES:
        files.extend(iter_tree(tree))
    files.extend(iter_dist())
    return sorted(set(files), key=lambda path: path.relative_to(ROOT).as_posix())


def add_file(archive: zipfile.ZipFile, path: Path) -> dict:
    data = path.read_bytes()
    name = path.relative_to(ROOT).as_posix()
    info = zipfile.ZipInfo(name, date_time=FIXED_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    archive.writestr(info, data)
    return {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def knowledge_inventory() -> dict:
    local = [path for path in (ROOT / "backend/data/documents").iterdir() if path.is_file()]
    sample = json.loads((ROOT / "backend/data/ohr_bench/sample.json").read_text(encoding="utf-8"))
    formats = sorted({path.suffix.lstrip(".").lower() for path in local} | {"txt"})
    return {
        "count": len(local) + len(sample["rows"]),
        "formats": formats,
        "local_documents": sorted(path.name for path in local),
        "ohr_rows": len(sample["rows"]),
        "ohr_dataset": sample["dataset"],
        "ohr_revision": sample["revision"],
        "note": "本地多格式业务文档，加上按固定上游版本导出的 8 份 OHR-Bench 页级文本。",
    }


def verify_requirements(files: list[Path], knowledge: dict) -> dict:
    relative = {path.relative_to(ROOT).as_posix() for path in files}
    schemas = [
        name
        for name in (
            "backend/data/schema_reference.sql",
            "backend/data/Chinook_Sqlite.sql",
            "backend/app/schema_catalog.py",
            "backend/app/chinook.py",
        )
        if name in relative
    ]
    if len(schemas) < 3:
        raise RuntimeError(f"Schema definition files incomplete: {schemas}")
    if knowledge["count"] < 10:
        raise RuntimeError(f"Knowledge documents below 10: {knowledge['count']}")
    if len(knowledge["formats"]) < 3:
        raise RuntimeError(f"Knowledge formats too few: {knowledge['formats']}")

    requirements = (ROOT / "backend/requirements.txt").read_text(encoding="utf-8").splitlines()
    pinned = [line for line in requirements if line.strip() and not line.strip().startswith("#")]
    unpinned = [line for line in pinned if not PINNED_REQUIREMENT.match(line.strip())]
    if unpinned:
        raise RuntimeError(f"Unpinned backend requirements: {unpinned}")

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    main_py = (ROOT / "backend/app/main.py").read_text(encoding="utf-8")
    if VERSION not in readme:
        raise RuntimeError("README version does not match VERSION")
    if f'version="{VERSION}"' not in main_py:
        raise RuntimeError("FastAPI version does not match VERSION")

    forbidden = [
        name
        for name in relative
        if name.endswith((".db", ".sqlite", ".pyc", ".log"))
        or (Path(name).name == ".env" or (Path(name).name.startswith(".env.") and Path(name).name != ".env.example"))
        or (
            any(part in name.split("/") for part in FORBIDDEN_PARTS)
            and not name.startswith(INCLUDE_DIST + "/")
        )
    ]
    if forbidden:
        raise RuntimeError(f"Forbidden files included: {forbidden[:10]}")

    return {
        "version_consistent": True,
        "schema_files": schemas,
        "knowledge_documents": knowledge["count"],
        "knowledge_formats": knowledge["formats"],
        "pinned_requirements": len(pinned),
        "env_example": "backend/.env.example" in relative,
        "readme": "README.md" in relative,
        "startup_scripts": sorted(name for name in relative if name.endswith((".ps1", ".bat"))),
        "backend_python_files": len([name for name in relative if name.startswith("backend/app/") and name.endswith(".py")]),
        "backend_test_files": len([name for name in relative if name.startswith("backend/tests/") and name.endswith(".py")]),
        "frontend_source_files": len([name for name in relative if name.startswith("frontend/src/")]),
        "no_secrets_or_generated_artifacts": True,
    }


def main() -> None:
    files = collect()
    knowledge = knowledge_inventory()
    checks = verify_requirements(files, knowledge)
    manifest = {
        "name": f"DataPilot V{VERSION.split('.')[0]}.{VERSION.split('.')[1]} 初赛源码包",
        "version": VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "runtime": {"python": "3.12", "node": ">=20"},
        "excludes": [
            ".venv",
            "node_modules",
            "__pycache__",
            "*.pyc",
            "*.db",
            "user uploads",
            "所有真实环境配置及密钥（仅保留.env.example）",
            "test-tmp-*",
        ],
        "knowledge_documents": knowledge,
        "competition_checks": checks,
        "files": [],
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUTPUT, "w") as archive:
        for path in files:
            manifest["files"].append(add_file(archive, path))
        for index, row in enumerate(json.loads((ROOT / "backend/data/ohr_bench/sample.json").read_text(encoding="utf-8"))["rows"], 1):
            name = f"knowledge/ohr-{index:02d}-{row['domain']}.txt"
            header = (
                f"Dataset: {knowledge['ohr_dataset']}\nRevision: {knowledge['ohr_revision']}\n"
                f"Document: {row['doc_name']}\nPage: {row['page_idx'] + 1}\n\n"
            )
            data = (header + row["gt_text"]).encode("utf-8")
            info = zipfile.ZipInfo(name, date_time=FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
            manifest["files"].append(
                {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            )
        ohr_names = [f"knowledge/ohr-{index:02d}-{row['domain']}.txt" for index, row in enumerate(json.loads((ROOT / "backend/data/ohr_bench/sample.json").read_text(encoding="utf-8"))["rows"], 1)]
        knowledge_names = list(ohr_names)

        # 本地多格式文档也放入 knowledge/，让「不少于 10 份、多格式」在一个目录内可直接清点
        local_docs = sorted(
            path for path in (ROOT / "backend/data/documents").iterdir() if path.is_file()
        )
        local_rows = []
        for index, path in enumerate(local_docs, 1):
            name = f"knowledge/local-{index:02d}-{path.name}"
            data = path.read_bytes()
            info = zipfile.ZipInfo(name, date_time=FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
            manifest["files"].append(
                {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            )
            knowledge_names.append(name)
            local_rows.append((name, path.suffix.lstrip(".").lower(), path.name))

        index_lines = [
            "# 知识库文档样本索引",
            "",
            f"共 {len(knowledge_names)} 份，覆盖 "
            + " / ".join(sorted({fmt for _, fmt, _ in local_rows} | {"txt"}))
            + " 五种格式。",
            "",
            "## 本地业务文档（可直接上传 / 检索）",
            "",
            "| 文件 | 格式 | 说明 |",
            "|---|---|---|",
        ]
        for name, fmt, origin in local_rows:
            index_lines.append(f"| `{name}` | {fmt} | 源文件 `backend/data/documents/{origin}` |")
        index_lines += [
            "",
            "## OHR-Bench 页级文本样本",
            "",
            "由 `backend/data/ohr_bench/sample.json` 按固定上游版本导出，"
            "每条含数据集、版本、文档名、页码与正文。",
            "",
            "| 文件 | 格式 |",
            "|---|---|",
        ]
        for name in ohr_names:
            index_lines.append(f"| `{name}` | txt |")
        index_data = ("\n".join(index_lines) + "\n").encode("utf-8")
        index_info = zipfile.ZipInfo("knowledge/README.md", date_time=FIXED_DATE)
        index_info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(index_info, index_data)
        manifest["files"].append(
            {
                "path": "knowledge/README.md",
                "bytes": len(index_data),
                "sha256": hashlib.sha256(index_data).hexdigest(),
            }
        )
        checks["knowledge_dir_files"] = len(knowledge_names)

        archive.writestr("MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))

    with zipfile.ZipFile(OUTPUT) as archive:
        bad = archive.testzip()
        if bad:
            raise RuntimeError(f"ZIP integrity failed at {bad}")

    digest = hashlib.sha256(OUTPUT.read_bytes()).hexdigest()
    checksum = OUTPUT.with_suffix(".zip.sha256.txt")
    checksum.write_text(f"{digest}  {OUTPUT.name}\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "output": str(OUTPUT),
                "bytes": OUTPUT.stat().st_size,
                "sha256": digest,
                "checksum_file": str(checksum),
                "files": len(files),
                "checks": checks,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
