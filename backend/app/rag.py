from collections import Counter
from pathlib import Path
import json
import math
import re
import hashlib
from .dense_embedding import similarities as dense_similarities
from .section_chunker import sections
from .ingest import load_persisted, read_document
from .evidence_roles import assess as assess_evidence_roles

DOCS_DIR = Path(__file__).resolve().parent.parent / "data" / "documents"
OHR_SAMPLE = Path(__file__).resolve().parent.parent / "data" / "ohr_bench" / "sample.json"
UPLOAD_DIR = Path(__file__).resolve().parent.parent / "data" / "uploads"
LOCAL_TEXT_FORMATS = {".md", ".txt", ".csv", ".json", ".html"}


def _token_list(text: str) -> list[str]:
    """Dependency-free tokens suited to mixed Chinese and English documents."""
    tokens: list[str] = []
    for chunk in re.findall(r"[\u4e00-\u9fff]+", text):
        tokens.extend(chunk[index:index + size] for size in (2, 3, 4) for index in range(len(chunk) - size + 1))
    words = [word.lower() for word in re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]+", text)]
    tokens.extend(words)
    # Character n-grams keep English retrieval useful under small spelling
    # errors (retrival/retrieval) without silently rewriting the user's text.
    for word in words:
        compact = re.sub(r"[^a-z0-9]", "", word)
        if len(compact) >= 5:
            tokens.extend("e3:" + compact[index:index + 3] for index in range(len(compact) - 2))
    return tokens


def _tokens(text: str) -> set[str]:
    return set(_token_list(text))


def _lexical_score(content: str, tokens: set[str]) -> int:
    lowered = content.lower()
    return sum(lowered.count(token.lower()) for token in tokens)


def _clean_text(content: str) -> str:
    abstract_start = content.find("With direct access")
    if 0 < abstract_start < 1200:
        content = content[abstract_start:]
    content = re.sub(r"\$\^?\{[^}]*\}\$", " ", content)
    content = re.sub(r"\\(?:quad|mathrm|text|title|author)\b", " ", content)
    content = content.replace("\\", " ").replace("$", " ")
    return re.sub(r"\s+", " ", content).strip()


def _chunks(content: str, target_chars: int = 900, overlap_chars: int = 140) -> list[str]:
    """Split long evidence into bounded, slightly overlapping retrieval units."""
    cleaned = _clean_text(content)
    if len(cleaned) <= target_chars:
        return [cleaned] if cleaned else []
    units = [part.strip() for part in re.split(r"(?<=[.!?。！？；;])\s*|\n+", cleaned) if part.strip()]
    chunks: list[str] = []
    current = ""
    for unit in units:
        if current and len(current) + len(unit) + 1 > target_chars:
            chunks.append(current)
            current = (current[-overlap_chars:] + " " + unit).strip()
        else:
            current = (current + " " + unit).strip()
        while len(current) > target_chars * 2:
            chunks.append(current[:target_chars])
            current = current[target_chars - overlap_chars:]
    if current:
        chunks.append(current)
    return chunks


def _best_passage(content: str, tokens: set[str]) -> str:
    cleaned = _clean_text(content)
    # A retrieval chunk is already bounded. Keeping its leading context is more
    # faithful for contracts and tables whose numbered clauses look like sentence
    # boundaries (for example "7. 1. 1") and would otherwise be fragmented.
    if len(cleaned) <= 900:
        if len(cleaned) <= 520:
            return cleaned
        lowered = cleaned.lower()
        starts = {0, len(cleaned) - 520}
        for token in tokens:
            position = lowered.find(token.lower())
            if position >= 0:
                starts.add(max(0, min(len(cleaned) - 520, position - 180)))
        start = max(starts, key=lambda value: (_lexical_score(cleaned[value:value + 520], tokens), -value))
        prefix = "…" if start else ""
        suffix = "…" if start + 520 < len(cleaned) else ""
        return prefix + cleaned[start:start + 520] + suffix
    passages = [part.strip() for part in re.split(r"(?<=[.!?。！？])\s+", cleaned) if len(part.strip()) >= 30]
    if not passages:
        return cleaned[:520]
    best_index = max(range(len(passages)), key=lambda index: (_lexical_score(passages[index], tokens), len(passages[index])))
    return " ".join(passages[max(0, best_index - 1):min(len(passages), best_index + 2)])[:520]


def _section_chunks(content: str, target_chars: int = 900):
    for section in sections(content):
        path = section["section_path"]
        prefix = "章节：" + " > ".join(path) + "。 " if path else ""
        for chunk in _chunks(section["text"], target_chars=target_chars):
            yield {"content": prefix + chunk, "section_path": path}


def _rank(question: str, candidates: list[dict]) -> list[dict]:
    """Rank chunks with BM25 plus a small exact-phrase bonus."""
    query_tokens = _token_list(question)
    query_terms = Counter(query_tokens)
    documents = [_token_list(item["content"]) for item in candidates]
    if not query_tokens or not documents:
        return []
    document_frequency = Counter(term for terms in documents for term in set(terms))
    average_length = sum(len(terms) for terms in documents) / len(documents) or 1
    inverse_frequencies = {
        term: math.log(1 + (len(documents) - frequency + 0.5) / (frequency + 0.5))
        for term, frequency in document_frequency.items()
    }
    query_vector = {term: frequency * inverse_frequencies.get(term, 0) for term, frequency in query_terms.items()}
    query_norm = math.sqrt(sum(weight * weight for weight in query_vector.values())) or 1
    phrase = re.sub(r"\s+", " ", question.lower()).strip()
    ranked: list[dict] = []
    for item, terms in zip(candidates, documents):
        frequencies = Counter(terms)
        bm25_score = 0.0
        for term, query_frequency in query_terms.items():
            frequency = frequencies[term]
            if not frequency:
                continue
            inverse_document_frequency = inverse_frequencies[term]
            denominator = frequency + 1.5 * (1 - 0.75 + 0.75 * len(terms) / average_length)
            bm25_score += inverse_document_frequency * frequency * 2.5 / denominator * min(query_frequency, 2)
        document_vector = {term: frequency * inverse_frequencies[term] for term, frequency in frequencies.items()}
        document_norm = math.sqrt(sum(weight * weight for weight in document_vector.values())) or 1
        vector_score = sum(query_vector.get(term, 0) * weight for term, weight in document_vector.items()) / (
            query_norm * document_norm
        )
        lexical_hits = _lexical_score(item["content"], set(query_tokens))
        # BM25 length normalization can over-favor very short notes. Raw term
        # evidence restores specificity while retaining BM25's corpus ranking.
        exact_bonus = 3.0 if phrase and phrase in item["content"].lower() else 0.0
        score = bm25_score + vector_score * 6 + lexical_hits * 1.5 + exact_bonus
        if score <= 0:
            continue
        result = {key: value for key, value in item.items() if key != "content"}
        result.update({
            "snippet": _best_passage(item["content"], set(query_tokens)), "score": round(bm25_score, 4),
            "bm25_score": round(bm25_score, 4), "vector_score": round(vector_score, 4),
            "hybrid_score": round(score, 4), "exact_bonus": exact_bonus, "lexical_hits": lexical_hits,
        })
        ranked.append(result)
    return sorted(ranked, key=lambda item: (item["hybrid_score"], item["lexical_hits"]), reverse=True)


def _semantic_rerank(question: str, ranked: list[dict], window: int = 24) -> tuple[list[dict], bool]:
    """Second-stage BGE rerank over a bounded sparse shortlist."""
    shortlist = ranked[:window]
    scores = dense_similarities(question, [item["snippet"] for item in shortlist])
    if not shortlist or scores is None:
        return ranked, False
    low = min(item["hybrid_score"] for item in shortlist)
    high = max(item["hybrid_score"] for item in shortlist)
    span = high - low
    for item, dense in zip(shortlist, scores):
        sparse = (item["hybrid_score"] - low) / span if span else 1.0
        item["dense_score"] = round(float(dense), 4)
        item["rerank_score"] = round(sparse * 0.45 + max(0.0, float(dense)) * 0.55, 4)
    shortlist.sort(key=lambda item: (item["rerank_score"], item["hybrid_score"]), reverse=True)
    return [*shortlist, *ranked[window:]], True


def _page_evidence_text(raw_text: str, table_text: str, chart_text: str) -> str:
    """Compose page evidence with explicit source priority.

    Scanned pages carry two views of the same table: raw OCR order and the
    row/column structure reconstructed from box coordinates.  They used to be
    concatenated as equals, so a model comparing rows saw them as conflicting
    evidence.  Labelling the structured view as authoritative removes that
    ambiguity while keeping the raw text available for non-table content.
    """
    parts: list[str] = []
    if table_text:
        parts.append(
            "【表格结构｜由文字块坐标恢复，行列对应可信；涉及表格行列关系时以此为准】\n" + table_text
        )
        parts.append(
            "【OCR 原始文本｜扫描识别顺序，列序可能错乱，仅作参考；与上述表格结构冲突时以表格结构为准】\n" + raw_text
        )
    else:
        parts.append(raw_text)
    if chart_text:
        parts.append("【图表标注】\n" + chart_text)
    return "\n\n".join(part for part in parts if part)


def _candidates() -> list[dict]:
    candidates: list[dict] = []
    for path in sorted(DOCS_DIR.iterdir()):
        if not path.is_file() or path.suffix.lower() not in LOCAL_TEXT_FORMATS:
            continue
        for chunk_index, chunk in enumerate(_section_chunks(path.read_text(encoding="utf-8")), 1):
            candidates.append({"dataset": "本地业务知识库", "document": path.name, "chunk": chunk_index, **chunk})
    if OHR_SAMPLE.exists():
        sample = json.loads(OHR_SAMPLE.read_text(encoding="utf-8"))
        for row in sample["rows"]:
            for chunk_index, chunk in enumerate(_chunks(row["gt_text"]), 1):
                candidates.append({"dataset": sample["dataset"], "document": row["doc_name"], "domain": row["domain"], "page": row["page_idx"] + 1, "chunk": chunk_index, "revision": sample["revision"], "text_source": "human-verified ground truth", "content": chunk})
    if UPLOAD_DIR.exists():
        for path in UPLOAD_DIR.glob("*.json"):
            document = load_persisted(path)
            if document is None:
                continue
            chunk_size = document.get("complexity", {}).get("recommended_chunk_chars", 900)
            for page in document["pages"]:
                table_text = "\n".join(" | ".join(row) for table in page.get("tables", []) for row in table["rows"])
                chart_text = "\n".join(" ".join(str(value) for value in [chart.get("title"), *chart.get("x_axis_labels", []), *chart.get("y_axis_labels", []), *chart.get("legend_candidates", []), *chart.get("numeric_labels", [])] if value) for chart in page.get("charts", []))
                content = _page_evidence_text(page.get("text", ""), table_text, chart_text)
                for chunk_index, chunk in enumerate(_section_chunks(content, target_chars=chunk_size), 1):
                    candidates.append({"dataset": "用户导入知识库", "document": document["filename"], "page": page["page"], "chunk": chunk_index, "sha256": document["sha256"], "text_source": "OCR with layout candidates" if page.get("tables") or page.get("charts") else "OCR with page regions" if page.get("ocr") else "direct text extraction", "table_candidates": len(page.get("tables", [])), "chart_candidates": len(page.get("charts", [])), **chunk})
    return candidates


def compose_answer(question: str, sources: list[dict]) -> str:
    # Offline fallback must depend on retrieved evidence, never a question-
    # specific canned answer. Fluent synthesis belongs to the model adapter.
    if not sources:
        return '没有可用的检索证据。'
    if len(sources) == 1:
        return '检索原文（未生成综合回答）：' + sources[0]['snippet']
    excerpts = [f"[{item.get('document', '文档')}] {item['snippet']}" for item in sources]
    return '检索原文（未生成综合回答）：' + '；'.join(excerpts)


def indexed_candidates() -> list[dict]:
    """Content-versioned opaque identifiers, never client supplied file paths."""
    candidates = [{key: value for key, value in item.items() if key not in {'source_id', 'evidence_id'}}
                  for item in _candidates()]
    groups: dict[tuple, list[dict]] = {}
    for item in candidates:
        group = groups.setdefault((item['dataset'], item['document']), [])
        item.setdefault('chunk', len(group) + 1)
        group.append(item)
    for identity, chunks in groups.items():
        version = json.dumps([identity, chunks], ensure_ascii=False, sort_keys=True)
        source_id = hashlib.sha256(version.encode('utf-8')).hexdigest()[:24]
        for item in chunks:
            item['source_id'] = source_id
            key = f"{source_id}:{item.get('page', 0)}:{item['chunk']}:{item['content']}"
            item['evidence_id'] = hashlib.sha256(key.encode('utf-8')).hexdigest()[:24]
    return candidates


def knowledge_documents() -> list[dict]:
    documents: dict[str, dict] = {}
    for item in indexed_candidates():
        entry = documents.setdefault(item['source_id'], {
            'id': item['source_id'], 'document': item['document'], 'dataset': item['dataset'],
            'chunks': 0, 'pages': [],
        })
        entry['chunks'] += 1
        if item.get('page') and item['page'] not in entry['pages']:
            entry['pages'].append(item['page'])
    return list(documents.values())


def evidence_chunk(evidence_id: str) -> dict | None:
    return next((item for item in indexed_candidates() if item['evidence_id'] == evidence_id), None)


def _expand_neighbor_context(item: dict, candidates: list[dict], radius: int = 1) -> dict:
    """Attach adjacent chunks from the same document/page without changing rank."""
    page = item.get('page')
    chunk = item.get('chunk')
    if not isinstance(chunk, int):
        return item
    neighbors = [candidate for candidate in candidates
                 if candidate.get('source_id') == item.get('source_id')
                 and candidate.get('page') == page
                 and isinstance(candidate.get('chunk'), int)
                 and abs(candidate['chunk'] - chunk) <= radius]
    neighbors.sort(key=lambda candidate: candidate['chunk'])
    item['neighbor_chunks'] = [candidate['chunk'] for candidate in neighbors] or [chunk]
    if len(neighbors) <= 1:
        return item
    combined = ' '.join(_clean_text(candidate.get('content', '')) for candidate in neighbors).strip()
    item['snippet'] = combined[:2400]
    item['context_expansion'] = 'same_document_adjacent_chunks'
    return item


def _passes_relevance(item: dict, best: dict, position: int) -> bool:
    """Do not fill Top-K with weak evidence merely because one token overlaps."""
    # Custom/offline rank adapters may return an already-qualified result
    # without internal score fields.  Apply the threshold only to candidates
    # scored by the built-in retriever.
    if not any(key in item for key in ('hybrid_score', 'lexical_hits', 'dense_score', 'exact_bonus')):
        return True
    dense = float(item.get('dense_score', 0) or 0)
    lexical_hits = int(item.get('lexical_hits', 0) or 0)
    exact = float(item.get('exact_bonus', 0) or 0) > 0
    relative = float(item.get('hybrid_score', 0)) / max(float(best.get('hybrid_score', 0)), 1e-9)
    strong = exact or lexical_hits >= 2 or dense >= 0.42
    return strong if position == 0 else strong and relative >= 0.45


def search(question: str, limit: int = 2, source_id: str | None = None):
    candidates = indexed_candidates()
    if source_id is not None:
        scoped = [item for item in candidates if item['source_id'] == source_id]
        if not scoped:
            # 上传文档的 id 是 sha256 前 16 位，与知识库分块的 source_id（24 位）
            # 属于两个命名空间。这里按文件名做一次映射，
            # 保证"上传截图后只问这份表"这条路径可用。
            try:
                persisted = read_document(source_id)
            except Exception:  # noqa: BLE001
                persisted = None
            name = persisted.get('filename') if isinstance(persisted, dict) else None
            if name:
                scoped = [item for item in candidates if item.get('document') == name]
        candidates = scoped
        if not candidates:
            raise ValueError('所选文档不存在或内容已更新，请刷新文档列表。')
    ranked, dense_used = _semantic_rerank(question, _rank(question, candidates))
    results: list[dict] = []
    seen: set[tuple] = set()
    best = ranked[0] if ranked else {}
    for position, item in enumerate(ranked):
        if not _passes_relevance(item, best, position):
            continue
        identity = (item["dataset"], item["document"], item.get("page"))
        if identity in seen:
            continue
        seen.add(identity)
        item = _expand_neighbor_context(dict(item), candidates)
        item["rank"] = len(results) + 1
        try:
            from .semantic_contract import catalog as semantic_contract_catalog
            contract_documents = {contract['document'] for contract in semantic_contract_catalog()}
        except (ImportError, OSError, ValueError):
            contract_documents = set()
        item['evidence_type'] = 'metric_contract' if item.get('document') in contract_documents else 'document_fact'
        item["evidence_qualification"] = assess_evidence_roles(item["snippet"])
        item["retrieval_method"] = "BM25 + sparse TF-IDF shortlist + BGE semantic rerank" if dense_used else "BM25 + sparse TF-IDF vector + exact phrase bonus"
        results.append(item)
        if len(results) >= limit:
            break
    return results
