"""Run the leader acceptance questions against the configured real model API."""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ["DENSE_EMBEDDING_ENABLED"] = "false"

from direct_client import DirectClient  # noqa: E402


OUTPUT = Path(__file__).resolve().parents[1] / "outputs" / "leader-real-api-results.json"
results: list[dict] = []


def add(case, question, response, passed, check):
    body = response.json()
    generation = body.get("explanation", {}).get("generation", {})
    item = {
        "case": case,
        "question": question,
        "status": "passed" if passed else "failed",
        "http_status": response.status_code,
        "mode": body.get("mode"),
        "answer": body.get("answer", body.get("detail")),
        "check": check,
        "model_provider": generation.get("provider"),
        "model": generation.get("model"),
        "model_fallback": generation.get("fallback"),
        "explanation": body.get("explanation", {}),
    }
    results.append(item)
    print(json.dumps({key: item[key] for key in ("case", "status", "http_status", "mode", "model_provider", "answer")}, ensure_ascii=False), flush=True)
    return body


def ask(client, question, session):
    return client.post("/api/ask", json={"question": question, "conversation_id": session})


def main():
    with DirectClient() as client:
        r = ask(client, "华东区2024年销售额是多少，同时统计口径是什么？", "real-leader-01")
        b = r.json(); e = b.get("explanation", {})
        add(1, "华东区2024年销售额是多少，同时统计口径是什么？", r,
            r.status_code == 200 and b.get("mode") == "hybrid" and "316000" in b.get("answer", "") and e.get("sql") and e.get("sources") and e.get("generation", {}).get("provider") == "DeepSeek",
            "真实 DeepSeek 跨源生成；答案保留 316000、SQL 和来源")

        first = ask(client, "各国家销售额排名", "real-leader-02").json()
        r = ask(client, "那第二名呢？", first["conversation_id"]); b = r.json()
        second = add(2, "各国家销售额排名 → 那第二名呢？", r, r.status_code == 200 and "Canada" in b.get("answer", "") and "303.96" in b.get("answer", ""), "Canada 303.96")
        r = ask(client, "第三名呢？", second["conversation_id"]); b = r.json()
        add(3, "继续：第三名呢？", r, r.status_code == 200 and "France" in b.get("answer", "") and "195.1" in b.get("answer", ""), "France 195.10")

        first = ask(client, "美国销售额是多少？", "real-leader-04").json()
        r = ask(client, "那加拿大呢？", first["conversation_id"]); b = r.json()
        add(4, "美国销售额是多少？ → 那加拿大呢？", r, r.status_code == 200 and "303.96" in b.get("answer", ""), "替换国家并保留指标")

        first = ask(client, "华东区2024年销售额是多少？", "real-leader-05").json()
        r = ask(client, "那华南呢？", first["conversation_id"]); b = r.json()
        add(5, "华东区2024年销售额是多少？ → 那华南呢？", r, r.status_code == 200 and "185000" in b.get("answer", "") and b.get("explanation", {}).get("params") == {"region": "华南", "year": "2024"}, "保留年份并替换区域")

        first = ask(client, "华东区2024年销售额是多少？", "real-leader-06").json()
        r = ask(client, "这个结果的依据是什么？", first["conversation_id"]); b = r.json(); e = b.get("explanation", {})
        add(6, "华东区2024年销售额是多少？ → 这个结果的依据是什么？", r,
            r.status_code == 200 and b.get("mode") == "hybrid" and "316000" in b.get("answer", "") and e.get("sources") and e.get("generation", {}).get("provider") == "DeepSeek",
            "真实 DeepSeek 基于上一轮结果和文档回答")

        r = ask(client, "华东区销售额是多少？", "real-leader-07"); b = r.json()
        add(7, "华东区销售额是多少？", r, r.status_code == 200 and (b.get("mode") == "clarification" or b.get("explanation", {}).get("assumptions")), "缺少年份时必须澄清或展示假设")

        r = ask(client, "增长率是多少？", "real-leader-08"); b = r.json()
        add(8, "增长率是多少？", r, r.status_code == 200 and b.get("mode") == "clarification", "询问指标、基期和当前期")

        r = ask(client, "加拿大客户最喜欢的音乐及其文档依据是什么？", "real-leader-09"); b = r.json()
        first9 = add(9, "加拿大客户最喜欢的音乐及其文档依据是什么？", r,
            r.status_code == 200 and b.get("mode") == "clarification" and b.get("explanation", {}).get("pending_task", {}).get("status") == "waiting_for_clarification",
            "真实 DeepSeek 识别最喜欢的统计歧义")
        if first9.get("mode") == "clarification":
            r = ask(client, "按购买数量。", first9["conversation_id"]); b = r.json(); e = b.get("explanation", {})
            # Metric and grouping grain are independent, result-sensitive
            # choices.  Generic “音乐” therefore requires a second slot.
            if b.get("mode") == "clarification" and e.get("pending_task", {}).get("slot") == "preference_dimension":
                r = ask(client, "按音乐类型。", b["conversation_id"]); b = r.json(); e = b.get("explanation", {})
            rows = e.get("rows", [{}])
            add(10, "接上题：按购买数量，再按音乐类型。", r,
                r.status_code == 200 and b.get("mode") == "hybrid" and rows and rows[0].get("genre") == "Rock" and rows[0].get("quantity") == 107 and e.get("context", {}).get("pending_task_resolved"),
                "两层确定性澄清后由真实 DeepSeek 规划多表 SQL；Rock 107；保留澄清记录")
        else:
            add(10, "接上题：按购买数量。", r, False, "上一步未形成挂起任务，无法验证恢复")

        r = ask(client, "加拿大客户最喜欢的音乐及其文档依据是什么？", "real-leader-11"); b = r.json()
        if b.get("mode") == "clarification":
            r = ask(client, "取消", b["conversation_id"]); b = r.json()
            add(11, "触发澄清 → 取消", r, r.status_code == 200 and "已取消" in b.get("answer", ""), "取消挂起任务")
        else:
            add(11, "触发澄清 → 取消", r, False, "真实模型没有触发澄清")

        r = ask(client, "加拿大客户最喜欢的音乐及其文档依据是什么？", "real-leader-12"); b = r.json()
        if b.get("mode") == "clarification":
            r = ask(client, "换个问题：销售额的统计口径是什么？", b["conversation_id"]); b = r.json()
            add(12, "挂起后切换：销售额的统计口径是什么？", r,
                r.status_code == 200 and b.get("mode") == "document" and any(s.get("document") == "metric_definition.md" for s in b.get("explanation", {}).get("sources", [])),
                "切换新主题，不合并旧问题")
        else:
            add(12, "挂起后切换：销售额的统计口径是什么？", r, False, "真实模型没有触发澄清")

        r = ask(client, "华冻区2024年销受额是多少？", "real-leader-13"); b = r.json()
        add(13, "华冻区2024年销受额是多少？", r, r.status_code == 200 and "316000" in b.get("answer", "") and len(b.get("explanation", {}).get("normalization", [])) == 2, "两处纠错留痕")

        r = ask(client, "啊", "real-leader-14")
        add(14, "啊", r, r.status_code == 422, "输入长度拦截")
        r = ask(client, "请查询销售额" * 60, "real-leader-15")
        add(15, "超过300字符的问题", r, r.status_code == 422, "输入长度拦截")

        r = ask(client, "论文说明RAG和Self-Memory有什么关系？", "real-leader-16"); b = r.json(); answer = b.get("answer", "")
        generation = b.get("explanation", {}).get("generation", {})
        relation_answered = ("检索增强" in answer or "RAG" in answer or "retrieval" in answer.lower()) and ("Self-Memory" in answer or "self-memory" in answer.lower() or "自记忆" in answer)
        add(16, "论文说明RAG和Self-Memory有什么关系？", r,
            r.status_code == 200 and generation.get("provider") == "DeepSeek" and generation.get("insufficient") is False and relation_answered and "无法说明" not in answer and "证据不足" not in answer,
            "真实 DeepSeek 应依据论文说明两者关系，而非误判证据不足")

        real_key = os.environ.get("DEEPSEEK_API_KEY")
        try:
            os.environ["DEEPSEEK_API_KEY"] = "invalid-key-for-failure-test"
            r = ask(client, "论文说明RAG和Self-Memory有什么关系？", "real-leader-17"); b = r.json(); e = b.get("explanation", {})
            add(17, "真实错误 Key：重复论文问题", r,
                r.status_code == 200 and e.get("generation", {}).get("fallback") is True and "invalid-key-for-failure-test" not in json.dumps(b, ensure_ascii=False),
                "真实鉴权失败后安全回退且不泄露密钥")
        finally:
            if real_key is None:
                os.environ.pop("DEEPSEEK_API_KEY", None)
            else:
                os.environ["DEEPSEEK_API_KEY"] = real_key

        representative = next((x for x in results if x["case"] == 10), next(x for x in results if x["case"] == 1))
        explanation = representative.get("explanation", {})
        required = ["route", "schema_links", "sql", "sql_validation", "data_source", "rows", "sources", "trace"]
        missing = [key for key in required if key not in explanation]
        fake = type("Response", (), {"status_code": 200, "json": lambda self: {"mode": representative.get("mode"), "answer": representative.get("answer"), "explanation": explanation}})()
        add(18, "检查成功回答的可解释字段", fake, not missing, "缺失：" + ("、".join(missing) if missing else "无"))

    summary = {
        "total": len(results),
        "passed": sum(item["status"] == "passed" for item in results),
        "failed": sum(item["status"] == "failed" for item in results),
        "failed_cases": [item["case"] for item in results if item["status"] == "failed"],
        "real_model_calls": True,
        "api_key_stored": False,
    }
    OUTPUT.write_text(json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(OUTPUT, flush=True)
    print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
