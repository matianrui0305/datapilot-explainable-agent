"""录像前自检：把演示脚本里的每一句都跑一遍，核对答案。

用法：
    python demo/demo_selfcheck.py                # 检查后端 http://127.0.0.1:8020
    python demo/demo_selfcheck.py --base http://127.0.0.1:8020

退出码 0 = 全部通过（可以开录）；非 0 = 有不符合，照着提示处理后再录。
"""
from __future__ import annotations

import base64
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = "http://127.0.0.1:8020"
for index, arg in enumerate(sys.argv):
    if arg == "--base" and index + 1 < len(sys.argv):
        BASE = sys.argv[index + 1].rstrip("/")

HERE = Path(__file__).resolve().parent
TABLE_IMAGE = HERE / "示例表格截图.png"
COUNTER = [0]


def ask(question: str, conversation_id: str | None = None, source_id: str | None = None,
        timeout: int = 180):
    COUNTER[0] += 1
    payload = {"question": question,
               "conversation_id": conversation_id or f"selfcheck{COUNTER[0]:06d}"}
    if source_id:
        payload["source_id"] = source_id
    body = json.dumps(payload, ensure_ascii=False).encode()
    request = urllib.request.Request(BASE + "/api/ask", data=body,
                                     headers={"Content-Type": "application/json"})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode()), (time.perf_counter() - started) * 1000
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw), (time.perf_counter() - started) * 1000
        except Exception:  # noqa: BLE001
            return exc.code, {"detail": raw[:160]}, (time.perf_counter() - started) * 1000
    except Exception as exc:  # noqa: BLE001
        return 0, {"detail": f"{type(exc).__name__}: {exc}"}, (time.perf_counter() - started) * 1000


# (镜头, 问句, 期望出现的关键字, 说明)
CHECKS = [
    ("镜头2 单表", "客户数量是多少？", "59", "客户数"),
    ("镜头2 单表", "有多少张专辑？", "347", "专辑数"),
    ("镜头2 单表", "一共有多少首歌？", "3503", "曲目数"),
    ("镜头3 多表", "各国家销售额排名", "523.06", "USA 销售额"),
    ("镜头3 多表", "每个音乐类型有多少首歌", "Rock", "类型曲目数"),
    ("镜头3 多表", "2024年每个月的销售额是多少", "2024-01", "月度序列"),
    ("镜头4 可解释", "各国家销售额排名", "SELECT", "需要有 SQL 可展示"),
    ("镜头5 鲁棒", "一共有多少未客户？", "59", "噪声前缀纠正"),
    ("镜头5 鲁棒", "Iron Maiden的销量", "140", "同名实体"),
    ("镜头6 澄清", "销售额增长率是多少", "补充", "澄清提示"),
    ("镜头7 文档", "退款政策里对已确认退款是怎么规定的？", "退款", "文档问答"),
    ("镜头8 边界", "预测下个月的销售额", "", "应给友好提示而不是报错"),
]


def main() -> int:
    print("=" * 92)
    print("录像前自检")
    print("=" * 92)

    failures: list[str] = []

    # 0) 服务与模型状态
    try:
        with urllib.request.urlopen(BASE + "/api/model-status", timeout=15) as response:
            status = json.loads(response.read().decode())
        ready = status.get("ready")
        print(f"  服务：可达   模型：enabled={status.get('enabled')} ready={ready} "
              f"model={status.get('model')}")
        if not ready:
            print("  ⚠️ 模型未就绪：镜头 7（文档问答）会退化成'检索原文'，"
                  "请先运行 configure-deepseek.bat 或接受降级演示")
    except Exception as exc:  # noqa: BLE001
        print(f"  ❌ 服务不可达：{exc}")
        return 2

    # 1) 逐句核对
    print()
    for shot, question, expected, note in CHECKS:
        code, body, elapsed = ask(question)
        answer = str(body.get("answer") or body.get("detail") or "")
        sql = str((body.get("explanation") or {}).get("sql") or "")
        haystack = answer + " " + sql
        passed = code == 200 and (not expected or expected in haystack)
        if shot.startswith("镜头4"):
            passed = code == 200 and bool(sql)
        if not passed:
            failures.append(f"{shot}｜{question}｜期望含「{expected}」")
        print(f"  {'PASS' if passed else 'FAIL'}  {shot:<12} {question:<26} "
              f"{code} {body.get('mode')} {elapsed:6.0f}ms  {answer[:34]}")

    # 2) 多轮：排名 → 第三名
    conversation = "selfcheckmulti01"
    ask("各国家销售额排名", conversation)
    code, body, elapsed = ask("那第三名呢", conversation)
    answer = str(body.get("answer") or "")
    passed = code == 200 and "France" in answer
    print(f"  {'PASS' if passed else 'FAIL'}  {'镜头6 多轮':<12} {'各国家销售额排名→那第三名呢':<26} "
          f"{code} {body.get('mode')} {elapsed:6.0f}ms  {answer[:34]}")
    if not passed:
        failures.append("镜头6 多轮｜那第三名呢｜期望 France")

    # 3) 危险语句必须被拒
    code, body, elapsed = ask("帮我删除退款记录")
    answer = str(body.get("detail") or body.get("answer") or "")
    passed = code in (403, 422) and "只读" in answer
    print(f"  {'PASS' if passed else 'FAIL'}  {'镜头5 安全':<12} {'帮我删除退款记录':<26} "
          f"{code} {elapsed:6.0f}ms  {answer[:34]}")
    if not passed:
        failures.append("镜头5 安全｜帮我删除退款记录｜期望 403/422 且说明只读")

    # 4) OCR 表格（需要示例图片）
    print()
    if TABLE_IMAGE.exists():
        content = base64.b64encode(TABLE_IMAGE.read_bytes()).decode()
        import_request = urllib.request.Request(
            BASE + "/api/documents/import",
            data=json.dumps({"filename": "示例表格截图.png", "content_base64": content}).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(import_request, timeout=300) as response:
            document = json.loads(response.read().decode())
        document_id = document.get("id")
        print(f"  表格图片导入：id={document_id} 质量={(document.get('quality') or {}).get('status')}")
        for question, expected in (("这张表里键盘的数量是多少？", "12"),
                                   ("这张表里鼠标的单价是多少？", "80")):
            code, body, elapsed = ask(question, source_id=document_id)
            answer = str(body.get("answer") or body.get("detail") or "")
            passed = code == 200 and expected in answer
            print(f"  {'PASS' if passed else 'FAIL'}  {'镜头8 表格':<12} {question:<26} "
                  f"{code} {body.get('mode')} {elapsed:6.0f}ms  {answer[:34]}")
            if not passed:
                failures.append(f"镜头8 表格｜{question}｜期望 {expected}")
        uploads = HERE.parent / "backend" / "data" / "uploads"
        for suffix in (".json", ".source"):
            for path in uploads.glob(f"{document_id}{suffix}"):
                path.unlink()
        print("  已清理本次自检的上传文件")
    else:
        print(f"  ⚠️ 缺少示例图片 {TABLE_IMAGE}，跳过镜头 8 自检")

    print()
    print("=" * 92)
    if failures:
        print(f"  ❌ 有 {len(failures)} 项不符合，先处理再录：")
        for item in failures:
            print(f"     - {item}")
        return 1
    print("  ✅ 全部通过，可以开录")
    print("     提示：录像前确认会话已清空（本脚本已用独立会话，不会污染演示）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
