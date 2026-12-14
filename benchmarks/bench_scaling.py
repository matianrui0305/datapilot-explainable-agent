"""效率实测：不同数据规模下的端到端时延与阶段耗时（对应赛题"系统效率设计证明"）。

做法：
  父进程：备份官方库 → 依次把 1k / 2.5k(官方) / 10k 规模的库换成活动库 →
          每档起一个独立子进程压测（避免引擎缓存串档）→ 还原官方库。
  子进程：TestClient 打同一组问句（含单表/多表/同名实体/大表分组/文档/计算），
          记录 p50/min/max 与 explanation.trace.stages_ms，并单独测裸 SQL 耗时。

用法：
    python bench_scaling.py            # 全量（1k / 官方 / 10k）
    python bench_scaling.py --reps 7
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BACKEND = ROOT / "v10" / "backend"
OFFICIAL = BACKEND / "data" / "chinook-official.db"
BACKUP = BACKEND / "data" / "chinook-official.bench-backup.db"
RESULTS = ROOT / "outputs" / "bench"
SCALES = [
    ("小规模 1 千行", HERE / "db" / "chinook-1k.db"),
    ("官方库 2.2 千行", None),          # None = 用官方库本身
    ("中规模 1 万行", HERE / "db" / "chinook-10k.db"),
]

QUESTIONS = [
    ("单表计数", "客户数量是多少？"),
    ("单表计数", "有多少张专辑？"),
    ("单表过滤", "美国有多少客户"),
    ("多表聚合+分组", "各国家销售额排名"),
    ("多表排序 LIMIT", "销售额最高的国家是哪个"),
    ("同名实体+JOIN", "Iron Maiden的销量"),
    ("类型过滤+JOIN", "拉丁音乐类型销量是多少"),
    ("大表 GROUP BY", "每个音乐类型有多少首歌"),
    ("月度序列", "2024年每个月的销售额是多少"),
    ("文档检索(RAG)", "退款怎么处理？"),
    ("公式计算", "销售额 2000 元，退款 200 元，净销售额是多少"),
]

RAW_SQL = [
    ("裸SQL 单表计数", 'SELECT COUNT(*) AS value FROM "Customer"'),
    ("裸SQL 多表聚合", 'SELECT c."Country", ROUND(SUM(i."Total"), 2) AS total '
                     'FROM "Customer" c JOIN "Invoice" i ON c."CustomerId" = i."CustomerId" '
                     'GROUP BY c."Country" ORDER BY total DESC'),
    ("裸SQL 明细聚合", 'SELECT g."Name", SUM(il."Quantity") AS qty FROM "InvoiceLine" il '
                     'JOIN "Track" t ON t."TrackId" = il."TrackId" '
                     'JOIN "Genre" g ON g."GenreId" = t."GenreId" GROUP BY g."GenreId"'),
]


def counts(database: Path) -> dict[str, int]:
    connection = sqlite3.connect(database)
    try:
        return {
            "InvoiceLine": connection.execute('SELECT COUNT(*) FROM "InvoiceLine"').fetchone()[0],
            "Invoice": connection.execute('SELECT COUNT(*) FROM "Invoice"').fetchone()[0],
            "Customer": connection.execute('SELECT COUNT(*) FROM "Customer"').fetchone()[0],
        }
    finally:
        connection.close()


def child(reps: int, output: Path) -> None:
    """在独立进程里压测当前活动库。"""
    sys.path.insert(0, str(BACKEND))
    os.chdir(BACKEND)
    os.environ["DEEPSEEK_ENABLED"] = "false"
    os.environ["DENSE_EMBEDDING_ENABLED"] = "false"
    os.environ["OCR_WARMUP"] = "0"

    from fastapi.testclient import TestClient  # noqa: PLC0415
    from app.main import app  # noqa: PLC0415

    payload: dict = {"reps": reps, "app": [], "sql": []}
    with TestClient(app) as client:
        # 预热，避免首次导入/连接计入
        client.post("/api/ask", json={"question": "客户数量是多少？", "conversation_id": "warm000001"})
        for index, (kind, question) in enumerate(QUESTIONS):
            durations, stages = [], []
            for rep in range(reps):
                started = time.perf_counter()
                response = client.post("/api/ask", json={
                    "question": question,
                    "conversation_id": f"bench{index:02d}{rep:04d}",
                })
                durations.append((time.perf_counter() - started) * 1000)
                if rep == reps - 1 and response.status_code == 200:
                    stages.append(response.json().get("explanation", {}).get("trace", {})
                                  .get("stages_ms", {}))
            payload["app"].append({
                "kind": kind, "question": question, "status": response.status_code,
                "p50_ms": round(statistics.median(durations), 2),
                "min_ms": round(min(durations), 2), "max_ms": round(max(durations), 2),
                "stages_ms": stages[0] if stages else {},
            })

    connection = sqlite3.connect(f"file:{OFFICIAL.as_posix()}?mode=ro", uri=True)
    try:
        for name, sql in RAW_SQL:
            durations = []
            for _ in range(reps):
                started = time.perf_counter()
                connection.execute(sql).fetchall()
                durations.append((time.perf_counter() - started) * 1000)
            payload["sql"].append({"kind": name, "p50_ms": round(statistics.median(durations), 3),
                                   "min_ms": round(min(durations), 3)})
    finally:
        connection.close()

    payload["counts"] = counts(OFFICIAL)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def parent(reps: int) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    if not BACKUP.exists():
        shutil.copy2(OFFICIAL, BACKUP)
        print(f"  已备份官方库 → {BACKUP.name}")

    collected = []
    try:
        for label, database in SCALES:
            if database is None:
                shutil.copy2(BACKUP, OFFICIAL)
            else:
                if not database.exists():
                    raise SystemExit(f"缺少测试库 {database}，请先运行 build_scaled_db.py")
                shutil.copy2(database, OFFICIAL)
            for suffix in ("-wal", "-shm", "-journal"):
                stray = Path(str(OFFICIAL) + suffix)
                if stray.exists():
                    stray.unlink()
            current = counts(OFFICIAL)
            out = RESULTS / f"scale-{current['InvoiceLine']}.json"
            print(f"  压测 {label}（InvoiceLine={current['InvoiceLine']}）…", flush=True)
            subprocess.run([sys.executable, str(Path(__file__).resolve()),
                            "--child", str(out), "--reps", str(reps)],
                           check=True, cwd=str(ROOT))
            payload = json.loads(out.read_text(encoding="utf-8"))
            payload["label"] = label
            collected.append(payload)
    finally:
        shutil.copy2(BACKUP, OFFICIAL)
        for suffix in ("-wal", "-shm", "-journal"):
            stray = Path(str(OFFICIAL) + suffix)
            if stray.exists():
                stray.unlink()
        after = counts(OFFICIAL)
        print(f"  已还原官方库：InvoiceLine={after['InvoiceLine']} "
              f"Invoice={after['Invoice']} Customer={after['Customer']}")

    write_csv(collected)
    write_markdown(collected, reps)


def write_csv(collected: list[dict]) -> None:
    lines = ["规模,InvoiceLine行数,类别,问句,p50(ms),min(ms),max(ms),database阶段(ms),retrieval阶段(ms)"]
    for payload in collected:
        for item in payload["app"]:
            stages = item.get("stages_ms") or {}
            lines.append(",".join([
                payload["label"], str(payload["counts"]["InvoiceLine"]), item["kind"],
                '"' + item["question"] + '"', str(item["p50_ms"]), str(item["min_ms"]),
                str(item["max_ms"]), str(stages.get("database", "")),
                str(stages.get("retrieval", "")),
            ]))
    (RESULTS / "efficiency.csv").write_text("\n".join(lines) + "\n", encoding="utf-8-sig")

    sql_lines = ["规模,裸SQL项目,p50(ms),min(ms)"]
    for payload in collected:
        for item in payload["sql"]:
            sql_lines.append(f"{payload['label']},{item['kind']},{item['p50_ms']},{item['min_ms']}")
    (RESULTS / "efficiency-rawsql.csv").write_text("\n".join(sql_lines) + "\n", encoding="utf-8-sig")
    print(f"  已写出 {RESULTS / 'efficiency.csv'}")


def write_markdown(collected: list[dict], reps: int) -> None:
    out = ["# 系统效率实测（不同数据规模）", "",
           f"- 采集方式：FastAPI TestClient 端到端调用，每问句 {reps} 次取中位数",
           "- 关闭 DeepSeek 与稠密向量，隔离网络与模型波动，只测系统自身开销",
           "- 三档规模：小规模 1 千行 / 官方库 2.2 千行 / 中规模 1 万行（InvoiceLine 行数）", ""]

    out.append("## 一、端到端时延（ms）")
    out.append("")
    header = "| 类别 | 问句 | " + " | ".join(p["label"] for p in collected) + " |"
    out.append(header)
    out.append("|" + "---|" * (2 + len(collected)))
    for index, (kind, question) in enumerate(QUESTIONS):
        cells = []
        for payload in collected:
            item = payload["app"][index]
            cells.append(f"{item['p50_ms']:.1f}")
        out.append(f"| {kind} | {question} | " + " | ".join(cells) + " |")

    out.append("")
    out.append("## 二、裸 SQL 耗时（ms，剥离应用层，看数据库本身）")
    out.append("")
    out.append("| 项目 | " + " | ".join(p["label"] for p in collected) + " |")
    out.append("|" + "---|" * (1 + len(collected)))
    for index, (name, _) in enumerate(RAW_SQL):
        cells = [f"{p['sql'][index]['p50_ms']:.3f}" for p in collected]
        out.append(f"| {name} | " + " | ".join(cells) + " |")

    out.append("")
    out.append("## 三、规模与耗时关系")
    out.append("")
    for index, (kind, question) in enumerate(QUESTIONS):
        values = [(p["counts"]["InvoiceLine"], p["app"][index]["p50_ms"]) for p in collected]
        low, high = values[0], values[-1]
        if low[0] > 0:
            ratio_data = high[0] / low[0]
            ratio_time = high[1] / low[1] if low[1] else 0
            out.append(f"- **{kind}**（{question}）：数据行 {low[0]}→{high[0]}（×{ratio_data:.1f}），"
                       f"耗时 {low[1]:.1f}→{high[1]:.1f} ms（×{ratio_time:.1f}）")

    (RESULTS / "efficiency.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"  已写出 {RESULTS / 'efficiency.md'}")


if __name__ == "__main__":
    args = sys.argv[1:]
    reps = 5
    if "--reps" in args:
        reps = int(args[args.index("--reps") + 1])
    if "--child" in args:
        child(reps, Path(args[args.index("--child") + 1]).resolve())
    else:
        parent(reps)
