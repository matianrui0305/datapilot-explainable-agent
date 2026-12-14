"""Explicit real-provider probe for generic semantic ambiguity and recovery.

This is intentionally separate from pytest: running ordinary regression tests
must never spend a configured API quota. Results never contain the API key.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from direct_client import DirectClient
from app.deepseek_client import settings


OUTPUT = Path(__file__).resolve().parents[1] / "outputs" / "semantic-live-results.json"


def main() -> int:
    config = settings()
    if not config["ready"]:
        raise SystemExit("DeepSeek is not enabled/configured; API key is never printed.")
    checks: list[dict] = []
    with DirectClient() as client:
        first = client.post("/api/ask", json={
            "question": "加拿大客户最喜欢的音乐类型及其文档依据是什么？",
            "conversation_id": "semantic-live-recovery",
        }).json()
        second_response = client.post("/api/ask", json={
            "question": "按购买数量。", "conversation_id": first["conversation_id"],
        })
        second = second_response.json()
        rows = second.get("explanation", {}).get("rows", [])
        first_row = rows[0] if rows else {}
        # The guarded SQL planner may choose different harmless output aliases;
        # acceptance checks semantic values rather than spelling of projection labels.
        genre = next((value for value in first_row.values() if str(value).lower() == "rock"), None)
        quantity = next((value for value in first_row.values() if value == 107), None)
        checks.append({
            "name": "clarification_recovery",
            "passed": first.get("mode") == "clarification"
                      and second_response.status_code == 200
                      and second.get("mode") == "hybrid"
                      and bool(rows) and genre == "Rock" and quantity == 107,
            "first_mode": first.get("mode"), "second_status": second_response.status_code,
            "second_mode": second.get("mode"), "rows": rows[:3],
            "answer": second.get("answer", second.get("detail")),
        })

        for index, question in enumerate((
            "加拿大听众最吃香的曲风是什么？",
            "加拿大听众心头好是哪类歌？",
        ), 1):
            response = client.post("/api/ask", json={
                "question": question, "conversation_id": f"semantic-live-open-{index}",
            })
            body = response.json()
            pending = body.get("explanation", {}).get("pending_task", {})
            checks.append({
                "name": f"unseen_wording_{index}", "question": question,
                "passed": response.status_code == 200 and body.get("mode") == "clarification"
                          and pending.get("status") == "waiting_for_clarification",
                "status": response.status_code, "mode": body.get("mode"),
                "answer": body.get("answer", body.get("detail")),
                "slot": pending.get("slot"), "options": pending.get("options", []),
            })

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": config["model"], "real_model_calls": True,
        "api_key_stored": False, "checks": checks,
        "passed": all(item["passed"] for item in checks),
        "limitations": "Three development probes on public sample data; not an independent accuracy benchmark.",
    }
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"model": report["model"], "passed": report["passed"],
                      "checks": [{"name": x["name"], "passed": x["passed"]} for x in checks]}, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="Explicitly allow paid provider calls")
    arguments = parser.parse_args()
    if not arguments.run:
        parser.error("No model was called. Pass --run only when provider usage is authorized.")
    raise SystemExit(main())
