"""Auditable, adaptive Schema candidate retrieval.

This baseline uses sparse character n-gram embeddings so it works offline.  The
interface is deliberately replaceable by a dense embedding provider later.
"""
from __future__ import annotations

from collections import Counter
from math import sqrt
import re

from .schema_catalog import SCHEMA_CATALOG
from .terminology import terminology
from .dense_embedding import similarities as dense_similarities


DOMAIN_HINTS = {
    "staff": ("员工", "客服", "销售代表", "主管"),
    "playlist": ("歌单", "播放列表"),
    "customer": ("客户", "用户", "购买者", "消费者", "听众", "国家"),
    "music": ("音乐", "曲目", "歌曲", "曲风", "流派", "类型", "专辑", "艺术家"),
    "order": ("购买", "订单", "发票", "消费", "金额", "销售额", "销量"),
    "operations": ("经营", "区域", "退款", "净销售额", "华东", "华南", "华北"),
}


def _grams(text: str) -> Counter:
    text = re.sub(r"\s+", "", text.lower())
    return Counter(text[i:i+n] for n in (1, 2, 3) for i in range(max(0, len(text)-n+1)))


def _cosine(left: Counter, right: Counter) -> float:
    if not left or not right:
        return 0.0
    dot = sum(value * right.get(key, 0) for key, value in left.items())
    norm = sqrt(sum(v*v for v in left.values()) * sum(v*v for v in right.values()))
    return dot / norm if norm else 0.0


def _document(table: dict) -> str:
    columns = " ".join(
        f"{col['name']} {col.get('meaning', '')} {' '.join(col.get('aliases', []))} "
        f"{' '.join(col.get('sample_values', []))} "
        f"{' '.join(f'{alias} {value}' for alias, value in col.get('value_aliases', {}).items())}"
        for col in table["columns"]
    )
    return f"{table['name']} {table.get('meaning', '')} {table.get('description', '')} {' '.join(table.get('aliases', []))} {columns}"


def _sparse_score(question_vector: Counter, table: dict) -> float:
    """Separate identity and fields so adding metadata cannot dilute a match."""
    identity = f"{table['name']} {table.get('meaning', '')} {' '.join(table.get('aliases', []))}"
    field_scores = [_cosine(question_vector, _grams(f"{column['name']} {column.get('meaning', '')} {' '.join(column.get('aliases', []))}")) for column in table['columns']]
    return max(_cosine(question_vector, _grams(identity)),
               _cosine(question_vector, _grams(_document(table))),
               max(field_scores, default=0.0))


def retrieve(question: str, initial_k: int = 4, expanded_k: int = 8) -> dict:
    """Return candidates and visibly report whether search scope was expanded."""
    qvec = _grams(question)
    approved_terms = [item for item in terminology.list() if item.get("status") == "approved" and item.get("term") in question]
    tables = SCHEMA_CATALOG["tables"]
    documents = [_document(table) for table in tables]
    dense_scores = dense_similarities(question, documents)
    hinted_domains = {
        domain for domain, words in DOMAIN_HINTS.items() if any(word in question for word in words)
    }
    metric_anchors = {name for metric in SCHEMA_CATALOG.get('metrics', [])
                      if any(alias in question for alias in metric.get('aliases', []))
                      and any(hint in question for hint in metric.get('dimension_hints', []))
                      for name in metric.get('required_tables', [])}
    scored = []
    for index, table in enumerate(tables):
        semantic = _sparse_score(qvec, table)
        dense = dense_scores[index] if dense_scores is not None else 0.0
        domain = table.get("domain", "")
        domain_bonus = 0.18 if domain in hinted_domains else 0.0
        exact = [term for term in table.get("aliases", []) if term in question]
        value_hits = [f"{alias}={value}" for column in table.get('columns', [])
                      for alias, value in column.get('value_aliases', {}).items() if alias in question]
        reviewed = [item["term"] for item in approved_terms if str(item.get("target", "")).lower() in {table["name"].lower(), *(str(alias).lower() for alias in table.get("aliases", []))}]
        alias_bonus = min(0.35, 0.12 * len(exact))
        value_bonus = min(0.4, 0.2 * len(value_hits))
        reviewed_bonus = min(0.3, 0.2 * len(reviewed))
        score = min(1.0, semantic * (0.25 if dense_scores is not None else 0.6) + dense * 0.45 + domain_bonus + alias_bonus + value_bonus + reviewed_bonus)
        if table['name'] in metric_anchors:
            score = max(score, 0.55)
        scored.append({
            "table": table["name"], "source": table["source"],
            "score": round(score, 4), "dense_score": round(dense, 4) if dense_scores is not None else None,
            "sparse_score": round(semantic, 4),
            "evidence": [*(f"命中业务词：{term}" for term in exact), *(f"命中字段值：{term}" for term in value_hits), *(f"命中已审核术语：{term}" for term in reviewed), *( [f"命中业务域：{domain}"] if domain_bonus else []), *(['指标与维度口径要求此事实表'] if table['name'] in metric_anchors else [])],
            "schema": table,
        })
    scored.sort(key=lambda item: item["score"], reverse=True)
    initial = scored[:initial_k]
    expanded = not initial or initial[0]["score"] < 0.42 or len([x for x in initial if x["score"] >= 0.25]) < 2
    selected = scored[:expanded_k if expanded else initial_k]
    # Widen uncertain searches, but do not pad a confident result with weak
    # lexical matches. Foreign-key bridge completion is done by the planner.
    if selected and selected[0]["score"] >= 0.42:
        threshold = max(0.25, selected[0]["score"] * 0.45)
        selected = [item for item in selected if item["score"] >= threshold]
    return {
        "method": "BGE 中文稠密 Embedding＋离线稀疏向量＋领域词典" if dense_scores is not None else "离线字符 n-gram 稀疏向量＋领域词典（稠密模型未启用或不可用）",
        "scope": "expanded" if expanded else "focused",
        "candidate_policy": "bounded expansion with confidence-relative pruning; planner adds FK bridges",
        "candidates": selected,
    }
