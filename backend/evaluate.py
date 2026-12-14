"""Run the competition baseline evaluation and write an auditable JSON report."""

from __future__ import annotations

import json
import argparse
import statistics
import time
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.rag import knowledge_documents


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT.parent / "outputs" / "evaluation.json"


def load_cases(name: str) -> list[dict]:
    return json.loads((ROOT / "evaluation" / name).read_text(encoding="utf-8"))


def timed_ask(client: TestClient, question: str, source_id: str | None = None) -> tuple[dict, float, int]:
    started = time.perf_counter()
    response = client.post("/api/ask", json={"question": question, **({'source_id': source_id} if source_id else {})})
    elapsed_ms = (time.perf_counter() - started) * 1000
    return response.json(), elapsed_ms, response.status_code


def evaluate_sql(client: TestClient, case: dict) -> dict:
    body, elapsed, status = timed_ask(client, case["question"])
    rows = body.get("explanation", {}).get("rows", [])
    actual = rows[0].get(case["row_key"]) if rows else None
    value_ok = isinstance(actual, (int, float)) and abs(actual - case["expected"]) < 0.01
    passed = status == 200 and body.get("explanation", {}).get("intent") == case["intent"] and value_ok
    if case.get('table'):
        sql = body.get('explanation', {}).get('sql', '')
        tables = re.findall(r'\b(?:FROM|JOIN)\s+["`\[]?(\w+)', sql, re.I)
        passed = passed and tables == [case['table']] and len(rows) == 1
    return {**case, "passed": passed, "actual": actual, "status": status, "latency_ms": round(elapsed, 2)}


def evaluate_rag(client: TestClient, case: dict, source_id: str | None = None) -> dict:
    body, elapsed, status = timed_ask(client, case["question"], source_id)
    sources = body.get("explanation", {}).get("sources", [])
    top = sources[0] if sources else {}
    expected_rank = next((index for index, source in enumerate(sources, 1) if source.get("document") == case["document"]), None)
    expected_phrases = case.get('answer_contains_any') or [case['answer_contains']]
    answer_hit = any(phrase.lower() in body.get('answer', '').lower() for phrase in expected_phrases)
    source_hit = top.get('document') == case['document']
    scope_ok = source_id is None or (bool(sources) and all(item.get('source_id') == source_id for item in sources))
    passed = status == 200 and source_hit and answer_hit and scope_ok
    return {**case, "passed": passed, 'answer_keyword_hit': answer_hit, 'scope_ok': scope_ok,
            'actual_answer': body.get('answer'), 'generation': body.get('explanation', {}).get('generation'),
            "actual_document": top.get("document"), "expected_rank": expected_rank, "top3_hit": expected_rank is not None and expected_rank <= 3, "status": status, "latency_ms": round(elapsed, 2)}


def evaluate_interaction(client: TestClient, case: dict) -> dict:
    started = time.perf_counter()
    if case["type"] in {"follow_up", "scope_follow_up"}:
        first = client.post("/api/ask", json={"question": case["first_question"]})
        response = client.post("/api/ask", json={"question": case["question"], "conversation_id": first.json().get("conversation_id")})
    else:
        response = client.post("/api/ask", json={"question": case["question"]})
    elapsed = (time.perf_counter() - started) * 1000
    body = response.json()
    answer_ok = case["answer_contains"].lower() in body.get("answer", "").lower()
    document_ok = case.get("document") is None or any(source.get("document") == case["document"] for source in body.get("explanation", {}).get("sources", []))
    expected_mode = {"hybrid": "hybrid", "follow_up": "data", "scope_follow_up": "data", "calculation": "calculation"}[case["type"]]
    passed = response.status_code == 200 and body.get("mode") == expected_mode and answer_ok and document_ok
    return {**case, "passed": passed, "actual_mode": body.get("mode"), "actual_answer": body.get("answer"), "status": response.status_code, "latency_ms": round(elapsed, 2)}


def summary(results: list[dict]) -> dict:
    latencies = [row["latency_ms"] for row in results]
    passed = sum(row["passed"] for row in results)
    result = {
        "passed": passed,
        "total": len(results),
        "accuracy": round(passed / len(results), 4),
        "latency_ms_mean": round(statistics.mean(latencies), 2),
        "latency_ms_max": round(max(latencies), 2),
    }
    if results and "top3_hit" in results[0]:
        result["top3_accuracy"] = round(sum(row["top3_hit"] for row in results) / len(results), 4)
        # Missing retrievals contribute zero; dropping them inflates MRR.
        result["mean_reciprocal_rank"] = round(statistics.mean(
            1 / row["expected_rank"] if row["expected_rank"] else 0 for row in results), 4)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--transport", choices=("http", "direct"), default="http")
    args = parser.parse_args()
    if args.transport == "direct":
        from direct_client import DirectClient
        client_context = DirectClient()
    else:
        client_context = TestClient(app)
    with client_context as client:
        sql = [evaluate_sql(client, case) for case in load_cases("nl2sql_cases.json")]
        rag = [evaluate_rag(client, case) for case in load_cases("rag_cases.json")]
        interactions = [evaluate_interaction(client, case) for case in load_cases("interaction_cases.json")]
        single_table = [evaluate_sql(client, case) for case in load_cases('single_table_cases.json')]
        documents = {item['document']: item['id'] for item in knowledge_documents() if item['dataset'] != '用户导入知识库'}
        single_document = [evaluate_rag(client, case, documents[case['document']]) for case in load_cases('rag_cases.json')]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "transport": args.transport,
        "method": "exact intent/value for NL2SQL; top-1 source plus keyword in ANSWER ONLY for RAG; explicit single-table and single-document scope checks; end-to-end interaction checks",
        "limitations": ["Fixed public development cases, not unseen-question generalization.",
                        "RAG answer-keyword checks are not full semantic correctness or faithfulness judgments.",
                        "MRR includes missing retrievals as zero."],
        "nl2sql": {"summary": summary(sql), "cases": sql},
        "rag": {"summary": summary(rag), "cases": rag},
        "interactions": {"summary": summary(interactions), "cases": interactions},
        'single_table': {'summary': summary(single_table), 'cases': single_table},
        'single_document': {'summary': summary(single_document), 'cases': single_document},
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(OUTPUT), **{name: report[name]['summary'] for name in
                    ('nl2sql', 'rag', 'interactions', 'single_table', 'single_document')}}, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(row["passed"] for row in sql + rag + interactions + single_table + single_document) else 1)


if __name__ == "__main__":
    main()
