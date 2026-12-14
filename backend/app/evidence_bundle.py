"""Normalize answer provenance into a user-facing, testable evidence bundle."""

from __future__ import annotations

import re
from decimal import Decimal

from sqlalchemy import text

from .database import SessionLocal
from .chinook import ChinookSession, init_chinook


TABLE_PATTERN = re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z_][\w.]*)", re.IGNORECASE)
FIELD_PATTERN = re.compile(r"\b([A-Za-z_][\w]*)\.([A-Za-z_][\w]*)\b")


def _json_value(value):
    if isinstance(value, Decimal):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _sales_record_provenance(sql: str, params: dict) -> dict | None:
    """Return actual contributing local-demo records for supported filters."""
    if not re.search(r"\bsales_records\b", sql, re.IGNORECASE):
        return None
    clauses, bound = [], {}
    if params.get("region") is not None:
        clauses.append("region = :region")
        bound["region"] = params["region"]
    if params.get("year") is not None:
        clauses.append("strftime('%Y', order_date) = :year")
        bound["year"] = str(params["year"])
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    summary_sql = (
        "SELECT COUNT(*) AS record_count, ROUND(SUM(amount), 2) AS gross_amount, "
        "ROUND(SUM(refunded), 2) AS confirmed_refunds, "
        "ROUND(SUM(amount - refunded), 2) AS net_sales FROM sales_records" + where
    )
    detail_sql = (
        "SELECT id AS record_id, region, order_date, amount, refunded, "
        "ROUND(amount - refunded, 2) AS net_sales_contribution "
        "FROM sales_records" + where + " ORDER BY order_date, id LIMIT 20"
    )
    with SessionLocal() as session:
        summary = session.execute(text(summary_sql), bound).mappings().one()
        total = int(summary["record_count"])
        records = [
            {key: _json_value(value) for key, value in row._mapping.items()}
            for row in session.execute(text(detail_sql), bound)
        ]
    return {
        "record_kind": "contributing_source_records",
        "table": "sales_records",
        "primary_key": "sales_records.id",
        "fields": [
            "sales_records.region", "sales_records.order_date",
            "sales_records.amount", "sales_records.refunded",
        ],
        "filter_params": bound,
        "total_matching_records": total,
        "summary": {key: _json_value(value) for key, value in summary.items()},
        "summary_text": (
            f"订单金额 {summary['gross_amount']} − 已确认退款 {summary['confirmed_refunds']} "
            f"= 净销售额 {summary['net_sales']}"
        ),
        "shown_records": len(records),
        "truncated": total > len(records),
        "records": records,
    }


def _chinook_provenance(explanation: dict, params: dict, result_rows: list[dict]) -> dict | None:
    """Expose bounded, actual Chinook rows for common aggregate answers."""
    intent = explanation.get("intent")
    init_chinook()
    if intent in {"customer_count", "country_customer_count"}:
        clauses, bound = [], {}
        if params.get("country") is not None:
            clauses.append('"Country" = :country')
            bound["country"] = params["country"]
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        count_sql = 'SELECT COUNT(*) FROM "Customer"' + where
        detail_sql = (
            'SELECT "CustomerId" AS customer_id, "FirstName" AS first_name, '
            '"LastName" AS last_name, "Country" AS country FROM "Customer"' +
            where + ' ORDER BY "CustomerId" LIMIT 20'
        )
        with ChinookSession() as session:
            total = int(session.execute(text(count_sql), bound).scalar_one())
            records = [dict(row) for row in session.execute(text(detail_sql), bound).mappings()]
        return {
            "record_kind": "counted_source_records", "table": "Customer",
            "primary_key": "Customer.CustomerId",
            "fields": ["Customer.CustomerId", "Customer.FirstName", "Customer.LastName", "Customer.Country"],
            "filter_params": bound, "total_matching_records": total,
            "summary": {"customer_count": total}, "summary_text": f"客户原始记录计数 = {total}",
            "shown_records": len(records),
            "truncated": total > len(records), "records": records,
        }
    if intent == "top_customer" and result_rows:
        customer_id = result_rows[0].get("customer_id")
        if customer_id is None:
            return None
        with ChinookSession() as session:
            records = [dict(row) for row in session.execute(text(
                'SELECT "InvoiceId" AS invoice_id, "InvoiceDate" AS invoice_date, '
                '"BillingCountry" AS billing_country, "Total" AS amount '
                'FROM "Invoice" WHERE "CustomerId" = :customer_id ORDER BY "InvoiceDate", "InvoiceId"'
            ), {"customer_id": customer_id}).mappings()]
        total = round(sum(float(row["amount"]) for row in records), 2)
        return {
            "record_kind": "ranking_winner_contributing_records", "table": "Invoice",
            "primary_key": "Invoice.InvoiceId",
            "fields": ["Invoice.InvoiceId", "Invoice.InvoiceDate", "Invoice.BillingCountry", "Invoice.Total"],
            "filter_params": {"customer_id": customer_id}, "total_matching_records": len(records),
            "summary": {"invoice_count": len(records), "total_spend": total},
            "summary_text": f"该客户 {len(records)} 张发票金额合计 = {total}",
            "shown_records": len(records), "truncated": False, "records": records,
        }
    return None


def build(mode: str, answer: str, explanation: dict) -> dict:
    sql = explanation.get("sql") or ""
    params = explanation.get("params") if isinstance(explanation.get("params"), dict) else {}
    result_rows = explanation.get("rows") if isinstance(explanation.get("rows"), list) else []
    documents = []
    for source in explanation.get("sources") or []:
        snippet = (source.get("snippet") or "").strip()
        if not snippet:
            continue
        documents.append({
            "citation_id": source.get("citation_id") or (f"DOC{len(documents) + 1}"),
            "document": source.get("document"),
            "dataset": source.get("dataset"),
            "section_path": source.get("section_path") or [],
            "page": source.get("page"),
            "chunk": source.get("chunk"),
            "sha256": source.get("sha256"),
            "quote": snippet,
            "evidence_id": source.get("evidence_id"),
            "evidence_kind": "retrieved_document_excerpt",
        })

    # A structured query can consume a compiled business contract without
    # performing an ordinary RAG search.  Preserve the actual contract wording
    # as evidence instead of showing only its filename.
    known_quotes = {
        (item.get("document"), item.get("page"), item.get("quote"))
        for item in documents
    }
    for contract in explanation.get("semantic_contracts") or []:
        quote = (contract.get("original_text") or contract.get("definition") or "").strip()
        key = (contract.get("document"), contract.get("page"), quote)
        if quote and key not in known_quotes:
            documents.append({
                "citation_id": f"CONTRACT{len(documents) + 1}",
                "document": contract.get("document"),
                "dataset": "可信业务口径文档",
                "section_path": [contract.get("canonical_name")] if contract.get("canonical_name") else [],
                "page": contract.get("page"), "chunk": None,
                "sha256": contract.get("sha256"), "quote": quote,
                "evidence_id": contract.get("id"),
                "evidence_kind": "compiled_semantic_contract",
            })
            known_quotes.add(key)
        formula_source = contract.get("formula_source") or {}
        formula_quote = (formula_source.get("original_text") or "").strip()
        formula_key = (formula_source.get("document") or contract.get("document"),
                       formula_source.get("page") or contract.get("page"), formula_quote)
        if formula_quote and formula_key not in known_quotes:
            documents.append({
                "citation_id": f"CONTRACT{len(documents) + 1}",
                "document": formula_source.get("document") or contract.get("document"),
                "dataset": "可信业务口径文档",
                "section_path": [contract.get("canonical_name"), "计算公式"],
                "page": formula_source.get("page") or contract.get("page"), "chunk": None,
                "sha256": formula_source.get("sha256") or contract.get("sha256"),
                "quote": formula_quote, "evidence_id": contract.get("id"),
                "evidence_kind": "compiled_semantic_contract_formula",
            })
            known_quotes.add(formula_key)

    calculation = None
    formula = explanation.get("formula")
    if isinstance(formula, dict):
        formula_record = formula.get("formula") if isinstance(formula.get("formula"), dict) else formula
        calculation = {
            "name": formula_record.get("name"),
            "template": formula_record.get("expression"),
            "inputs": formula.get("inputs") or {},
            "substituted": formula.get("substituted") or formula.get("expression"),
            "result": formula.get("result"),
            "unit": formula.get("unit"),
            "precision": formula.get("precision"),
            "document": formula_record.get("document"),
            "page": formula_record.get("page"),
            "sha256": formula_record.get("sha256"),
        }

    tables = list(dict.fromkeys(match.group(1) for match in TABLE_PATTERN.finditer(sql)))
    fields = list(dict.fromkeys(f"{match.group(1)}.{match.group(2)}" for match in FIELD_PATTERN.finditer(sql)))
    raw = _sales_record_provenance(sql, params) if sql else None
    if raw is None and sql:
        raw = _chinook_provenance(explanation, params, result_rows)
    data_evidence = None
    if sql or result_rows:
        data_evidence = {
            "data_source": explanation.get("data_source"),
            "tables": tables,
            "fields": fields,
            "result_rows": result_rows[:100],
            "result_row_count": len(result_rows),
            "source_records": raw,
            "record_disclosure": (
                "已展示参与计算的原始记录。" if raw
                else "当前查询仅保存结果行；未将聚合结果冒充原始记录。"
            ),
        }

    limitations = []
    if explanation.get("data_source") and "自建" in str(explanation.get("data_source")):
        limitations.append("当前经营数据为 DataPilot 自建演示样例，不代表真实企业经营数据。")
    if data_evidence and not raw and sql:
        limitations.append("此查询尚未展开全部贡献明细；可使用 SQL、参数和结果行复核。")
    return {
        "version": "1.0",
        "conclusion": answer,
        "mode": mode,
        "data_evidence": data_evidence,
        "document_evidence": documents,
        "calculation": calculation,
        "technical_trace": {
            "sql": sql or None,
            "params": params,
            "sql_validation": explanation.get("sql_validation"),
            "routing_decision": explanation.get("routing_decision"),
        },
        "limitations": limitations,
    }
