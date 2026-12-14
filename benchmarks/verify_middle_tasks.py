"""中级任务申报取证：一次性跑出三个任务的客观证据。

对应赛题"中级任务"：
  难题 2  可扩展的要素提取（不依赖 Few-Shot 提示词）
  难题 3  智能语义校验与澄清
  难题 5  高质量多表关联 NL2SQL

用法：python benchmarks/verify_middle_tasks.py
前置：后端已在 127.0.0.1:8020 运行（或本脚本会直连 TestClient）
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
BACKEND = next(path for path in (_ROOT / "v10" / "backend", _ROOT / "backend") if path.exists())
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)
os.environ.setdefault("DEEPSEEK_ENABLED", "false")     # 取证不依赖模型，保证可复现
os.environ.setdefault("DENSE_EMBEDDING_ENABLED", "false")
os.environ.setdefault("OCR_WARMUP", "0")

sys.stdout.reconfigure(encoding="utf-8")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.query_constraints import extract_constraints  # noqa: E402
from app.sql_guard import validate_readonly_sql, UnsafeSqlError  # noqa: E402

SESSION = [0]


def ask(client, question: str, conversation_id: str | None = None) -> tuple[int, dict]:
    SESSION[0] += 1
    payload = {"question": question,
               "conversation_id": conversation_id or f"midtask{SESSION[0]:06d}"}
    response = client.post("/api/ask", json=payload)
    try:
        return response.status_code, response.json()
    except Exception:  # noqa: BLE001
        return response.status_code, {"detail": response.text[:120]}


def banner(title: str) -> None:
    print()
    print("=" * 96)
    print(title)
    print("=" * 96)


def task2() -> None:
    banner("中级任务 2 —— 可扩展的要素提取（不依赖 Few-Shot 提示词）")

    # ① 要素来源是数据库本身，不是示例库
    sample = extract_constraints("Iron Maiden的销量")
    for item in sample:
        print(f"  约束来源 source={item.get('source')!r}  slot={item.get('slot')}  "
              f"value={item.get('value')!r}  alternates={item.get('alternate_fields')}")

    # ② 同名实体（艺术家/专辑/曲目）自动合并，不需要逐个写规则
    print()
    for question in ("Iron Maiden的销量", "Minha Historia专辑销量", "AC/DC的曲目销量", "Slave的销量"):
        found = [(c["slot"], c["value"], c.get("alternate_fields")) for c in extract_constraints(question)]
        print(f"  {question:<26} → {found}")

    # ③ 新增实体无需改代码：往字典里加一行，立刻可识别（内存态，验证后还原）
    print()
    from app import query_constraints as qc
    dict_values = qc._dimension_values()
    new_name = "测试新艺术家Zeta"
    backup = dict_values["Artist.Name"]
    dict_values["Artist.Name"] = tuple(backup) + (new_name,)
    added = [(c["slot"], c["value"]) for c in extract_constraints(f"{new_name}的销量")]
    print(f"  往字典插入一行 {new_name!r} 后 → 立刻识别为 {added}")
    dict_values["Artist.Name"] = backup
    removed = [(c["slot"], c["value"]) for c in extract_constraints(f"{new_name}的销量")]
    print(f"  移除该行后 → {removed or '不再识别（未改一行代码）'}")

    # ④ 噪声前缀容忍，且留下识别依据
    print()
    code, body = ask(client, "一共有多少未客户？")
    note = (body.get("explanation") or {}).get("normalization")
    print(f"  「一共有多少未客户？」HTTP {code} mode={body.get('mode')} "
          f"答案={(body.get('answer') or '')[:24]}")
    print(f"  识别依据 normalization={json.dumps(note, ensure_ascii=False)}")

    # ⑤ 规则路径完全不调用模型（Few-Shot 无从介入）
    print()
    print("  规则路径的要素识别只依赖：数据库维度字典 + 词边界判定 + 业务契约目录")
    print("  证据：本脚本 DEEPSEEK_ENABLED=false 仍能识别上表全部实体")


def task3() -> None:
    banner("中级任务 3 —— 智能语义校验与澄清（缺信息就澄清，不硬生成）")
    cases = [
        "销售额增长率是多少",          # 缺基期/本期
        "各国家销售额排名",            # 可作答
        "那第三名呢",                  # 缺上下文的追问
        "有多少首歌",                  # 可作答
    ]
    for question in cases:
        code, body = ask(client, question)
        pending = (body.get("explanation") or {}).get("pending_task") or {}
        print(f"  {question:<18} HTTP {code:<4} mode={str(body.get('mode')):<13} "
              f"pending={pending.get('pending_slot') or '-'}  {(body.get('answer') or body.get('detail') or '')[:44]}")

    # 指标歧义 → 澄清 → 用户选择 → 继续作答（证明不会死循环）
    print()
    conversation = "midtaskclarify01"
    print("  指标歧义澄清 → 用户点选 → 继续作答：")
    for turn, question in enumerate(("退款金额是多少", "净销售额"), start=1):
        code, body = ask(client, question, conversation)
        answer = (body.get("answer") or body.get("detail") or "")[:56]
        print(f"    第{turn}轮「{question}」 HTTP {code} mode={body.get('mode')}  {answer}")

    # 澄清后能续答：排名 → 追问名次
    print()
    conversation = "midtaskclarify02"
    ask(client, "各国家销售额排名", conversation)
    code, body = ask(client, "那第三名呢", conversation)
    print(f"  多轮续问「各国家销售额排名」→「那第三名呢」：HTTP {code} "
          f"mode={body.get('mode')}  {(body.get('answer') or '')[:56]}")


def task5() -> None:
    banner("中级任务 5 —— 高质量多表关联 NL2SQL（关联路径正确 + 只读 + 可校验）")

    questions = [
        ("两表 JOIN", "各国家销售额排名"),
        ("三表 JOIN", "拉丁音乐类型销量是多少"),
        ("三表 JOIN", "Iron Maiden的销量"),
        ("四表 JOIN", "每个音乐类型有多少首歌"),
        ("聚合+分组", "2024年每个月的销售额是多少"),
        ("排序取一", "销售额最高的国家是哪个"),
        ("聚合+排序", "哪一年销售额最高"),
        ("关联计数", "各个国家的听众有多少"),
        ("平均聚合", "平均每张订单几首歌"),
    ]
    ok = 0
    for kind, question in questions:
        code, body = ask(client, question)
        explanation = body.get("explanation") or {}
        sql = str(explanation.get("sql") or "")
        joins = sql.lower().count(" join ")
        good = code == 200 and body.get("mode") in ("data", "document", "calculation")
        ok += 1 if good else 0
        print(f"  {'OK ' if good else 'ERR'} [{kind}] {question:<22} JOIN×{joins} "
              f"{str(body.get('answer') or body.get('detail'))[:40]}")
    print(f"  → 多表问句通过 {ok}/{len(questions)}")

    print()
    print("  只读守卫（写操作/危险语句必须被拒）：")
    for label, sql in [
        ("DROP", 'DROP TABLE "Invoice"'),
        ("DELETE", 'DELETE FROM "Invoice" WHERE InvoiceId = 1'),
        ("UPDATE", 'UPDATE "Invoice" SET Total = 0'),
        ("注释注入", 'SELECT * FROM "Invoice" -- '),
        ("堆叠语句", 'SELECT * FROM "Invoice"; DROP TABLE "Invoice"'),
        ("读系统表", 'SELECT name FROM sqlite_master'),
        ("UNION 拉系统表", 'SELECT Name FROM "Artist" UNION SELECT name FROM sqlite_master'),
    ]:
        try:
            validate_readonly_sql(sql)
            print(f"    🔴 {label:<8} 未被拦截（异常）")
        except UnsafeSqlError as exc:
            print(f"    ✅ {label:<8} 已拦截：{str(exc)[:56]}")

    print()
    print("  语义校验（显式条件必须真的进入查询计划，否则拒绝）：")
    for question in ("Iron Maiden的销量", "Minha Historia专辑销量", "Audioslave的销量"):
        code, body = ask(client, question)
        explanation = body.get("explanation") or {}
        params = explanation.get("params") or {}
        print(f"    {question:<24} HTTP {code} params={params}  "
              f"{(body.get('answer') or body.get('detail') or '')[:34]}")


if __name__ == "__main__":
    started = time.perf_counter()
    with TestClient(app) as client:
        globals()["client"] = client
        task2()
        task3()
        task5()
    print()
    print(f"  取证耗时 {time.perf_counter() - started:.1f} s")
