from contextlib import asynccontextmanager
import json
import base64
import binascii
import os
import re
import sys
import time
import uuid
from pathlib import Path
from decimal import Decimal
from .context_resolver import resolve as resolve_reference, has_reference
from fastapi import FastAPI, HTTPException, Header, Response
from fastapi.exceptions import RequestValidationError
from fastapi.encoders import jsonable_encoder
from urllib.parse import quote
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from .agent import needs_clarification, route
from .database import SessionLocal, init_db
from .nl2sql import execute, plan
from .rag import OHR_SAMPLE, compose_answer, search, knowledge_documents, evidence_chunk
from .schema_linker import link
from .question_scope import supported
from .textnorm import collapse_repetition, normalize as normalize_text, surface_tolerance
from .plan_coverage import missing as plan_coverage_missing
from .plan_coverage import missing_by_value as plan_coverage_missing_by_value
from .chinook import ChinookSession, MUSIC_INTENTS, init_chinook, metadata
from .ingest import DocumentImportError, extract, list_documents, persist
from .ingest import read_document, original_content
from .conversation import conversations, ranking_follow_up, scope_follow_up, evidence_follow_up, select_history, merge_pending_reply, resolve_pending_selection
from .capabilities import CAPABILITIES
from .normalizer import normalize
from .formula import recognize
from .elements import extract_elements
from .semantic_validator import validate_plan, PlanSemanticError
from .schema_catalog import SCHEMA_CATALOG
from .deepseek_client import DeepSeekError, generate_grounded_answer, settings as model_settings
from .open_nl2sql import generate as generate_open_plan, execute as execute_open_plan, render as render_open_rows
from .terminology import terminology, admin_token_valid
from .charting import build_chart
from .dense_embedding import status as embedding_status
from .cross_source import retrieval_context
from .document_formula import catalog as formula_catalog, calculate as calculate_document_formula, FormulaError
from .formula_workflow import run as run_formula_workflow, METRICS as FORMULA_METRICS
from .comparison_query import recognize as recognize_comparison, execute as execute_comparison
from .semantic_contract import catalog as semantic_contract_catalog, relevant as relevant_semantic_contracts
from .clarification_policy import analyze as analyze_semantics, required_clarification, default_time_assumption
from .evidence_router import decide as decide_route
from .formula_query import resolve as resolve_formula_query
from .hybrid_orchestrator import task_graph as hybrid_task_graph, validate_consistency as validate_hybrid_consistency
from .evidence_bundle import build as build_evidence_bundle
from .dataset_import import (
    DatasetImportError, import_dataset, list_datasets, delete_dataset,
    query_with_chinook,
)
from .answerability import check as check_answerability


def _validate_semantic_plan(elements, sql_plan):
    """Never expose a plan-validation exception as a server crash."""
    try:
        return validate_plan(elements, sql_plan)
    except PlanSemanticError as exc:
        raise HTTPException(
            422,
            f"这个问法我没能可靠地对应到数据库字段（原因：{exc}）。"
            "可以换一种说法，例如「各国家销售额排名」「每个音乐类型的销量是多少」。",
        ) from exc

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    init_chinook()
    _warm_up()
    yield
    # 关停时把合并写里待落盘的会话立即刷出去（合并写默认最多 1 秒延迟）。
    try:
        conversations.flush()
    except Exception:  # noqa: BLE001
        pass


def _warm_up() -> None:
    """启动时预热 OCR 引擎（模型加载 1~3 秒，放在启动阶段而不是第一个用户请求）。

    演示场景里"上传一张截图问某列汇总"是最容易被点到的操作，
    首次请求卡 3 秒会明显掉分。这里只加载模型 + 跑一次极小图，开销可控；
    任何失败都静默忽略，绝不阻断启动（OCR 依赖缺失时行为与之前一致）。
    """
    if os.getenv("OCR_WARMUP", "1").strip() in {"0", "false", "False"}:
        return
    # 测试环境跳过：每个 TestClient 都会触发一次 lifespan，
    # 预热会把 pytest 从 9 秒拖到 90 秒，属于纯粹的浪费。
    if "pytest" in sys.modules:
        return
    try:
        from .ocr import _engine  # noqa: PLC0415 - 延迟导入，避免拖慢无 OCR 场景
        import numpy as np

        engine = _engine()               # 加载 ONNX 模型
        blank = np.full((48, 160, 3), 255, dtype=np.uint8)
        engine(blank, use_cls=False)     # 跑一次，预热推理内核
    except Exception:  # noqa: BLE001 - 预热失败不影响服务
        return

app = FastAPI(title="DataPilot API", version="1.0.2", lifespan=lifespan)


# 请求体校验失败时，FastAPI 默认会把 body 原样塞进错误响应；
# 如果 body 是非 UTF-8 字节（例如 application/octet-stream 的 0xff），
# 它的 jsonable_encoder 会在 bytes.decode() 处崩溃，500 掩盖掉真正的 422。
@app.exception_handler(RequestValidationError)
async def _safe_validation_handler(request, exc):
    from fastapi.responses import JSONResponse
    try:
        detail = jsonable_encoder(exc.errors(),
                                  custom_encoder={bytes: lambda b: b.decode("utf-8", "replace")})
    except Exception:  # noqa: BLE001
        detail = "请求内容格式不正确。"
    return JSONResponse(status_code=422, content={"detail": detail})



CORS_ORIGINS = [origin.strip() for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174,http://localhost:5175,http://127.0.0.1:5175").split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=300)
    conversation_id: str | None = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    # 上传文档的 id 是 sha256 前 16 位，知识库文档是 24 位；
    # 只允许 24 位会导致上传截图后无法只问这份表。两种长度都收。
    source_id: str | None = Field(default=None, pattern=r"^(?:[0-9a-f]{16}|[0-9a-f]{24})$")
    dataset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{24}$")

class ImportDocumentRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=160)
    content_base64: str = Field(min_length=1, max_length=14_000_000)
    semantic_contract_enabled: bool = False


class ImportDatasetRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=160)
    content_base64: str = Field(min_length=1, max_length=14_000_000)
    table_name: str | None = Field(default=None, max_length=64)


class FormulaCalculationRequest(BaseModel):
    formula_id: str = Field(pattern=r"^[0-9a-f]{24}$")
    inputs: dict[str, str | int | float]

class FormulaWorkflowRequest(BaseModel):
    formula_id: str = Field(pattern=r"^[0-9a-f]{24}$")
    bindings: dict[str, str] = Field(min_length=1, max_length=10)
    manual_inputs: dict[str, str | int | float] = Field(default_factory=dict, max_length=10)
    year: int = Field(default=2024, strict=True)
    region: str | None = Field(default=None, max_length=10)


@app.get('/api/workflows/formula-metrics')
def formula_workflow_metrics():
    return {'metrics': [{'id': key, 'label': value['label'], 'unit': value['unit']} for key, value in FORMULA_METRICS.items()],
            'years': [2024], 'regions': ['华东', '华南', '华北'], 'requires_user_confirmed_bindings': True}


@app.get('/api/semantic-contracts')
def semantic_contracts():
    """Auditable business meanings compiled from trusted local documents."""
    return {
        'contracts': semantic_contract_catalog(),
        'policy': 'trusted_or_operator_confirmed_document_contracts_are_authoritative',
        'upload_default': 'retrieval_only',
        'production_limit': 'V1.0 uses local-operator confirmation; multi-user RBAC is not implemented',
    }


@app.post('/api/workflows/sql-formula')
def sql_formula_workflow(request: FormulaWorkflowRequest):
    formula = next((item for item in formula_catalog() if item['id'] == request.formula_id), None)
    if formula is None:
        raise HTTPException(404, '公式不存在或原文已变化，请刷新公式列表。')
    try:
        with SessionLocal() as session:
            return run_formula_workflow(session, formula, request.bindings, request.manual_inputs, request.year, request.region)
    except FormulaError as exc:
        raise HTTPException(422, str(exc)) from exc

class TermSuggestionRequest(BaseModel):
    term: str = Field(min_length=1, max_length=40)
    candidates: list[str] = Field(min_length=1, max_length=8)
    context: str = Field(min_length=2, max_length=300)

class TermReviewRequest(BaseModel):
    decision: str = Field(pattern=r"^(approved|rejected|clarify)$")
    target: str | None = Field(default=None, max_length=100)
    reviewer: str = Field(min_length=1, max_length=80)


def traced(response: dict, trace_id: str, started: float, stages: dict[str, float], corrections: list[dict]) -> dict:
    response["explanation"]["evidence_bundle"] = build_evidence_bundle(
        response.get("mode", "unknown"), response.get("answer", ""), response["explanation"]
    )
    stages["total"] = (time.perf_counter() - started) * 1000
    response["explanation"]["trace"] = {
        "trace_id": trace_id,
        "stages_ms": {name: round(value, 2) for name, value in stages.items()},
    }
    response["explanation"]["normalization"] = corrections
    _log_slow_request(response, stages)
    return response


_SLOW_LOG = Path(__file__).resolve().parent.parent / "data" / "user" / "slow_requests.jsonl"
_SLOW_MS = float(os.getenv("SLOW_REQUEST_MS", "3000"))
_SLOW_LOG_MAX_BYTES = 512 * 1024


def _log_slow_request(response: dict, stages: dict[str, float]) -> None:
    """慢请求落盘，便于定位延迟尖峰。

    纯观测：不改响应、不改状态码、不抛异常（任何失败静默忽略），
    也不做网络/模型调用。文件超过 512KB 自动轮转，避免无限增长。
    """
    try:
        total = float(stages.get("total") or 0)
        if total < _SLOW_MS:
            return
        _SLOW_LOG.parent.mkdir(parents=True, exist_ok=True)
        if _SLOW_LOG.exists() and _SLOW_LOG.stat().st_size > _SLOW_LOG_MAX_BYTES:
            _SLOW_LOG.replace(_SLOW_LOG.with_suffix(".jsonl.1"))
        record = {
            "trace_id": (response.get("explanation", {}).get("trace") or {}).get("trace_id"),
            "mode": response.get("mode"),
            "route": response.get("explanation", {}).get("route"),
            "total_ms": round(total, 1),
            "stages_ms": {k: round(float(v), 1) for k, v in stages.items() if k != "total"},
        }
        with _SLOW_LOG.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - 观测逻辑绝不能影响主流程
        return


def _resolved_context(context_rewrite: dict | None, pending_context: dict | None) -> dict | None:
    context = dict((context_rewrite or {}).get("context") or {})
    if pending_context:
        context["pending_task_resolved"] = pending_context
    return context or None


def _condition_coverage(question: str, sql: str, params: dict) -> dict:
    """只观测、不拒绝：记录"用户说了、但 SQL/参数里没体现"的条件。

    为什么不拒绝：开放路径的是模型生成的 SQL，写法很自由（年份可能写成区间、
    国家可能写成别的形式），硬拦会误伤正常问句。这里只把结果放进 explanation，
    前端可当作"条件覆盖"提示，运维可据此统计真实丢失率。
    """
    try:
        gaps = plan_coverage_missing_by_value(question, sql, params)
    except Exception:  # noqa: BLE001 - 观测逻辑绝不能影响主流程
        return {"status": "unavailable", "missing": []}
    if not gaps:
        return {"status": "complete", "missing": [], "source": "open_path"}
    return {"status": "incomplete", "missing": gaps, "source": "open_path"}


def _is_chinook_question(question: str) -> bool:
    """是否是"音乐商店/Chinook 维度"的问题。

    这类答案的金额单位由源库决定，不适用本地经营样例里"人民币元"的口径，
    否则会把「曲目销售金额」错标成人民币。
    """
    from .intent_patterns import parse_genre_metric, parse_music_analysis
    if parse_genre_metric(question) is not None or parse_music_analysis(question) is not None:
        return True
    return bool(re.search(r"音乐商店|音乐类型|艺术家|专辑|曲目|歌手|乐队", question))


CHINOOK_UNIT_LABEL = "源库金额（Chinook 未声明币种）"


def _contracts_for_response(question: str, contract_hits: list | None,
                            is_chinook: bool | None = None) -> list | None:
    """把口径卡片挂进回答前做单位适配。

    本地经营样例（sales_records）的金额是人民币，Chinook 源库没有声明币种，
    所以 Chinook 结果不能沿用「人民币元」。只改单位标注，不动口径本身，
    以免丢掉 default_time_scope（丢了会让"拉丁销售额"这类问题又要求补时间范围）。

    is_chinook 由调用方按**数据源**给（计划意图 / local_only），
    不能只靠问题里的关键词——「各国家销售额排名」没有音乐词，但它查的是 Chinook。
    """
    if is_chinook is None:
        is_chinook = _is_chinook_question(question)
    if not contract_hits or not is_chinook:
        return contract_hits
    adjusted = []
    for item in contract_hits:
        if isinstance(item, dict) and item.get("unit"):
            item = {**item, "unit": CHINOOK_UNIT_LABEL}
        adjusted.append(item)
    return adjusted


_EVIDENCE_CLAUSE = re.compile(
    r"[，,、;；]\s*(?:依据是什么|依据何在|依据|口径是什么|口径依据|为什么|出处|来源是什么|怎么算的)\s*[？?。!]*$")


def _strip_evidence_clause(question: str) -> str:
    """去掉句尾"依据是什么"这类附加要求，用于判断数据部分能否用规则规划。"""
    stripped = _EVIDENCE_CLAUSE.sub("", question).strip()
    return stripped or question


FALLBACK_NOTE = "本条只给出可核验的部分，未包含开放式分析结论。"


def _annotate_fallback(response: dict, mode: str) -> None:
    """标注本次是降级回答，便于前端/评审看出边界，但不污染原有字段。"""
    explanation = response.setdefault("explanation", {})
    explanation["fallback_from"] = (
        "开放式 NL2SQL 未完成，已退回规则问数（仅数据部分）" if mode == "database"
        else "开放式 NL2SQL 未完成，已退回文档检索")
    limitations = explanation.get("limitations")
    if isinstance(limitations, list) and FALLBACK_NOTE not in limitations:
        limitations.append(FALLBACK_NOTE)
    answer = response.get("answer")
    if isinstance(answer, str) and FALLBACK_NOTE not in answer:
        response["answer"] = f"{answer} {FALLBACK_NOTE}"


def _unsupported_message() -> str:
    """面向用户的解释：不出现任何内部技术名词。"""
    return ("这个问题我目前没能给出可靠答案。可以换一种问法试试，"
            "例如「各国家销售额排名」「每个音乐类型的销量是多少」「销售额的口径是什么」；"
            "或者把它拆成两个问题分别问。")


def _unsupported_response(trace_id, started, stages, corrections, conversation_id,
                         original_question) -> dict:
    """无法给出可靠结论时的正常回答（200，不是报错框）。"""
    response = {
        "mode": "unsupported",
        "conversation_id": conversation_id,
        "answer": _unsupported_message(),
        "explanation": {
            "route": "开放式分析未完成 → 如实说明（不返回未经验证的结论）",
            "reason": "开放式 NL2SQL 没能给出可通过校验的结论",
            "suggestions": ["各国家销售额排名", "每个音乐类型的销量是多少", "销售额的口径是什么"],
            "limitations": ["本轮未生成结论；不会用未经验证的结果充数"],
        },
    }
    traced(response, trace_id, started, stages, corrections)
    conversations.put(conversation_id, original_question, response)
    return response


def _clarify_signature(slot, options) -> str:
    """一次澄清的指纹：槽位 + 选项值。用于识别"同一问题被反复提出"。"""
    values = []
    for option in options or []:
        if isinstance(option, str):
            values.append(option)
        elif isinstance(option, dict):
            values.append(str(option.get("value") or option.get("label") or ""))
    return f"{slot}|" + ",".join(sorted(values))


def _repeated_clarification(pending_context: dict | None, signature: str) -> bool:
    """这次要问的问题，和用户刚回答过的是同一个 → 再问也不会有新结果。"""
    previous = ((pending_context or {}).get("previous_clarify") or "")
    return bool(previous) and bool(signature) and previous == signature


def _clarification_rounds(pending_context: dict | None) -> int:
    """本会话里已经点选消解过多少次（用于给澄清次数封顶）。

    注意不能用 resolved_slots 的长度：同一个槽位反复消解会覆盖自身，长度永远不涨。
    """
    return int((pending_context or {}).get("attempts") or 0)


def _is_complete_new_question(question: str, pending: dict) -> bool:
    """Separate a new standalone query from a short answer to a pending slot."""
    normalized = re.sub(r"[\s？?。！!]", "", question).lower()
    for option in pending.get("options") or []:
        candidates = [str(option.get("label") or ""), str(option.get("value") or "")]
        if any(candidate and re.sub(r"\s", "", candidate).lower() in normalized for candidate in candidates):
            return False
    # Formula parameters and similarly structured replies may be longer, but a
    # self-contained business question has its own object and operation.
    return bool(re.search(
        r"(?:多少|是谁|是什么|怎么样|排名|最高|最低|合计|总计|说明|关系|为什么|怎么来的)",
        question,
    ))

@app.get("/health")
def health(): return {"status": "ok"}

@app.get("/")
def root():
    return {
        "name": "DataPilot API",
        "version": app.version,
        "status": "running",
        "docs": "/docs",
        "health": "/health",
        "frontend": "http://localhost:5173",
    }

@app.get('/api/dataset')
def dataset():
    init_chinook()
    return metadata()

@app.get('/api/document-dataset')
def document_dataset():
    if not OHR_SAMPLE.exists():
        return {"source": "本地业务知识库", "ohr_bench": "not installed"}
    sample = json.loads(OHR_SAMPLE.read_text(encoding='utf-8'))
    return {
        "source": sample["dataset"],
        "url": sample["dataset_url"],
        "revision": sample["revision"],
        "license": sample["license"],
        "sample_rows": len(sample["rows"]),
        "domains": sorted({row["domain"] for row in sample["rows"]}),
        "selection": sample["selection"],
    }

@app.get('/api/evaluation')
def evaluation():
    report_path = OHR_SAMPLE.parents[3] / "outputs" / "evaluation.json"
    if not report_path.exists():
        return {"status": "not_run", "hint": "在 backend 目录运行 python evaluate.py"}
    report = json.loads(report_path.read_text(encoding="utf-8"))
    return {
        "status": "ready",
        "generated_at": report["generated_at"],
        "method": report["method"],
        "transport": report.get("transport", "http"),
        "limitations": "固定开发案例的回归检查，不代表未知问题准确率；direct 模式不验证 HTTP 传输。",
        "nl2sql": report["nl2sql"]["summary"],
        "rag": report["rag"]["summary"],
        "interactions": report.get("interactions", {}).get("summary"),
        'single_table': report.get('single_table', {}).get('summary'),
        'single_document': report.get('single_document', {}).get('summary'),
    }

@app.get('/api/documents')
def documents():
    return {"documents": list_documents()}


@app.get('/api/knowledge-documents')
def searchable_documents():
    return {'documents': knowledge_documents(), 'scope': '本地文档、OHR样本及用户上传文档'}


@app.get('/api/evidence/{evidence_id}')
def retrieval_evidence(evidence_id: str):
    if not re.fullmatch(r'[0-9a-f]{24}', evidence_id):
        raise HTTPException(404, '引用不存在。')
    item = evidence_chunk(evidence_id)
    if item is None:
        raise HTTPException(404, '引用不存在或文档已更新，请重新提问获取最新引用。')
    return {**item, 'text': item['content'], 'text_scope': '索引文本（已清洗，非原文件版面）'}


@app.get('/api/documents/{document_id}/pages/{page_number}')
def document_page(document_id: str, page_number: int):
    try:
        document = read_document(document_id)
    except DocumentImportError as exc:
        raise HTTPException(404, str(exc)) from exc
    if page_number < 1 or page_number > len(document['pages']):
        raise HTTPException(404, '文档页码不存在。')
    page = document['pages'][page_number - 1]
    return {'id':document_id, 'filename':document['filename'], 'sha256':document['sha256'],
            'page':page_number, 'total_pages':len(document['pages']), 'text':page['text'][:20000],
            'text_truncated':len(page['text']) > 20000,
            'ocr':page.get('ocr',False), 'regions':page.get('regions',[])[:500],
            'regions_truncated':len(page.get('regions',[])) > 500,
            'tables':page.get('tables',[])[:20], 'charts':page.get('charts',[])[:20],
            'quality':document.get('quality'), 'coordinate_scope':'OCR坐标相对于原始渲染图片，表图结构为候选。'}


@app.get('/api/documents/{document_id}/original')
def download_original_document(document_id: str):
    try:
        document, content = original_content(document_id)
    except DocumentImportError as exc:
        raise HTTPException(404, str(exc)) from exc
    # HTML and other active content must download, never render in our origin.
    return Response(content, media_type='application/octet-stream', headers={
        'Content-Disposition': "attachment; filename*=UTF-8''" + quote(document['filename'], safe=''),
        'X-Content-Type-Options':'nosniff', 'Cache-Control':'no-store'})


@app.get('/api/formulas')
def formulas():
    return {"formulas": formula_catalog(), "scope": "明确文本等式的四则运算；不包含图像公式结构识别"}


@app.post('/api/formulas/calculate')
def formula_calculation(request: FormulaCalculationRequest):
    formula = next((item for item in formula_catalog() if item["id"] == request.formula_id), None)
    if formula is None:
        raise HTTPException(404, "公式不存在或原文已更新，请重新加载公式。")
    try:
        return calculate_document_formula(formula, request.inputs)
    except FormulaError as exc:
        raise HTTPException(422, str(exc)) from exc

@app.get('/api/capabilities')
def capabilities():
    return CAPABILITIES

@app.get('/api/schema')
def schema():
    return SCHEMA_CATALOG

@app.get('/api/model-status')
def model_status():
    return model_settings()

@app.get('/api/retrieval-status')
def retrieval_status():
    return embedding_status()

@app.get('/api/terminology')
def terminology_list():
    return {"terms": terminology.list(), "note": "pending 候选不会自动影响全局语义映射"}

@app.post('/api/terminology/suggestions')
def terminology_suggest(request: TermSuggestionRequest):
    return terminology.suggest(request.term, request.candidates, request.context)

@app.post('/api/terminology/{item_id}/review')
def terminology_review(item_id: str, request: TermReviewRequest, x_admin_token: str | None = Header(default=None)):
    if not admin_token_valid(x_admin_token):
        raise HTTPException(403, "管理员令牌无效或尚未配置 DATAPILOT_ADMIN_TOKEN。")
    if request.decision == "approved" and not (request.target or "").strip():
        raise HTTPException(422, "批准术语前必须填写映射目标。")
    try:
        return terminology.review(item_id, request.decision, request.target, request.reviewer)
    except KeyError as exc:
        raise HTTPException(404, "术语候选不存在。") from exc

@app.post('/api/documents/import')
def import_document(request: ImportDocumentRequest):
    try:
        content = base64.b64decode(request.content_base64, validate=True)
        document = extract(request.filename, content)
        document["semantic_contract_enabled"] = request.semantic_contract_enabled
        persist(document, content)
    except (binascii.Error, DocumentImportError) as exc:
        detail = "文件内容不是有效的 Base64。" if isinstance(exc, binascii.Error) else str(exc)
        raise HTTPException(422, detail) from exc
    return {
        "id": document["id"],
        "filename": document["filename"],
        "format": document["format"],
        "pages": len(document["pages"]),
        "sha256": document["sha256"],
        "quality": document["quality"],
        "complexity": document["complexity"],
        "outline": document["outline"],
        "extraction": document["extraction"],
        "semantic_contract_enabled": document["semantic_contract_enabled"],
        "status": "indexed",
    }


@app.get('/api/datasets')
def datasets_list():
    return {"datasets": list_datasets(), "policy": "independent_sqlite_read_only_attach"}


@app.post('/api/datasets/import')
def dataset_import(request: ImportDatasetRequest):
    try:
        content = base64.b64decode(request.content_base64, validate=True)
        item = import_dataset(request.filename, content, request.table_name)
    except (binascii.Error, DatasetImportError) as exc:
        detail = "文件内容不是有效的 Base64。" if isinstance(exc, binascii.Error) else str(exc)
        raise HTTPException(422, detail) from exc
    return {**item, "status": "ready", "main_database_modified": False}


@app.delete('/api/datasets/{dataset_id}')
def dataset_remove(dataset_id: str):
    if not re.fullmatch(r'[0-9a-f]{24}', dataset_id):
        raise HTTPException(422, '数据源编号格式无效。')
    try:
        return delete_dataset(dataset_id)
    except DatasetImportError as exc:
        raise HTTPException(404, str(exc)) from exc

# "文档意图词"：出现这些词说明用户在问定义/口径/制度，仍应走文档
_DOC_INTENT = re.compile(
    r"文档|文件|材料|资料|报告|政策|规定|条款|说明|定义|口径|依据|公式|标准|流程|售后|保修|索赔|制度|合同"
)
# "数据意图词"：出现这些词说明用户在要一个数据库里的事实
_DATA_SHAPE = re.compile(
    r"销量|销售额|收入|排名|最多|最高|最低|最少|前\d+|前三|前五|多少|数量|几位|几个|"
    r"客户|订单|发票|专辑|艺术家|曲目|音乐|国家|城市|区域|员工|播放列表"
)
_INSUFFICIENT = re.compile(r"证据不足|未提供|未包含|未提及|未涉及|没有.{0,6}(数据|信息|记录)|无法回答|无法判断")


def _data_shaped(question: str) -> bool:
    """是不是"要数据库事实"的问题（且没在问定义/制度）。"""
    return bool(_DATA_SHAPE.search(question)) and not bool(_DOC_INTENT.search(question))


# 文档检索的相关性下限。实测：真正相关的问句最佳分在 22.7~95.5，
# 不相关的只有 3.3~9.5，中间空档很大，取 12 足够安全。
RAG_MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "12"))


def _low_relevance(sources: list | None) -> bool:
    """检索结果的最佳分是否低于相关性下限。"""
    best = 0.0
    for item in sources or []:
        try:
            best = max(best, float((item or {}).get("score") or 0.0))
        except (TypeError, ValueError):
            continue
    return best < RAG_MIN_SCORE


def _insufficient(answer: str) -> bool:
    return bool(_INSUFFICIENT.search(str(answer or "")))


def _try_rule_path(question: str):
    """纯本地的规则路径尝试；能答就返回 (answer, rows)，否则 None。代价是毫秒级。"""
    try:
        if not supported(question):
            return None
        sql_plan = plan(question)
        residual = plan_coverage_missing(question, sql_plan)
        if residual:
            return None
        semantic_validation = _validate_semantic_plan(extract_elements(question), sql_plan)
        if semantic_validation.get("status") != "passed":
            return None
        session_factory = ChinookSession if sql_plan.intent in MUSIC_INTENTS else SessionLocal
        if sql_plan.intent in MUSIC_INTENTS:
            init_chinook()
        with session_factory() as session:
            data_answer, rows = execute(session, sql_plan)
        return data_answer, rows, sql_plan
    except Exception:  # noqa: BLE001 - 回退尝试绝不能影响主流程
        return None


_DOC_META_PATTERN = re.compile(
    r"(?:文档|文件|材料|资料).{0,6}"
    r"(?:讲|说|写|介绍|内容|关于|包含|是).{0,4}(?:什么|啥|哪些)"
)


def _document_meta_answer(question: str) -> dict | None:
    """「这份文档讲什么」这类元问题：列出可选文档，而不是 404。

    只处理"问文档整体内容"的问法；问具体事实的仍然走原来的检索与 404。
    """
    if not _DOC_META_PATTERN.search(question):
        return None
    # 用"可检索文档全集"（本地知识文档 + OHR 样本 + 用户上传），
    # 而不是只看上传列表——否则会答"还没有文档"，与实际相反。
    try:
        docs = knowledge_documents()
    except Exception:  # noqa: BLE001
        docs = []
    titles = [str(item.get("document") or item.get("title") or item.get("filename") or item.get("id"))
              for item in docs if isinstance(item, dict)][:8]
    if titles:
        detail = ("当前可检索的文档有 " + str(len(docs)) + " 份，例如：" +
                  "；".join(titles) + "。可以指定其中一份再问具体内容，例如「退款处理说明里怎么定义退款金额」。")
    else:
        detail = "当前还没有可检索的文档。"
    return {
        "mode": "clarification",
        "answer": detail,
        "explanation": {
            "route": "文档元问题 → 列出可选文档",
            "reason": "问题问的是文档整体，不是某个具体事实",
            "documents": [{"id": item.get("id"),
                           "title": item.get("document") or item.get("title") or item.get("filename")}
                          for item in docs if isinstance(item, dict)][:8],
        },
    }


def answer_document(request, question, conversation_id, trace_id, started, stages, corrections,
                    prefetched_sources=None, routing_decision=None, fallback_from=None):
    # 文档生成同样会调用模型，也纳入总时间预算，避免这条路径逃过限流。
    try:
        from .deepseek_client import set_budget as _set_budget
        _set_budget(float(os.getenv("OPEN_QUERY_BUDGET_SECONDS", "25")))
    except Exception:  # noqa: BLE001
        pass
    stage_started = time.perf_counter()
    try:
        sources = (prefetched_sources if prefetched_sources is not None else
                   (search(question, source_id=request.source_id) if request.source_id else search(question)))
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    stages['retrieval'] = (time.perf_counter() - stage_started) * 1000
    if not sources:
        # 文档元问题（"这份文档讲什么"）不是"没找到证据"，而是问到了范围之外，
        # 应该 200 并告诉用户有哪些文档，而不是 404。
        meta = _document_meta_answer(question)
        if meta is not None:
            return meta
        raise HTTPException(404, '所选范围没有找到相关证据，请换一种问法；不会使用其他文档代答。')
    generation = {'provider': 'deterministic', 'fallback': False}
    answer = compose_answer(question, sources)
    # 数据型问题却在文档里只捞到"低相关"片段时，别把不相关的原文当答案返回
    # （实测：相关问句最佳分 22.7~95.5，不相关 3.3~9.5，分得很开）。
    # 这里只把 answer 置为"证据不足"，让下面已有的"数据问题"分支接管：
    # 先试一次规则引擎，答不了就诚实说"这是数据库问题但表达不了"。
    # 用户显式指定了文档（source_id）时不介入：既然点名了这份文档，
    # 就应该在这份文档里回答，分数高低不影响这条语义。
    if not request.source_id and _data_shaped(question) and _low_relevance(sources):
        answer = "证据不足：检索到的文档与问题不相关。"
    elif model_settings()['ready']:
        try:
            generation = generate_grounded_answer(question, sources)
            answer = generation['answer']
        except DeepSeekError as exc:
            generation = {'provider': 'deterministic', 'fallback': True, 'reason': str(exc)}
    for index, source in enumerate(sources, 1):
        source['citation_id'] = f'DOC{index}'
    # 文档答不出、但问题其实是要数据库事实 → 先试一次规则引擎；再不行就诚实报不支持，
    # 而不是告诉用户"文档里没有"（那会让人以为数据不存在）。
    if _insufficient(answer) and _data_shaped(question) and not fallback_from:
        retried = _try_rule_path(question)
        if retried is not None:
            data_answer, rows, sql_plan = retried
            response = {"mode": "data", "conversation_id": conversation_id, "answer": data_answer,
                        "explanation": {
                            "route": "文档结论不足 → 回退数据库规则路径 → 结构化数据问数",
                            "intent": sql_plan.intent, "sql": sql_plan.sql,
                            "params": sql_plan.params, "rows": rows,
                            "data_source": ("官方 Chinook 1.4.5" if sql_plan.intent in MUSIC_INTENTS
                                            else "sales_records（自建经营销售样例）"),
                            "condition_coverage": {"status": "complete", "missing": [], "source": "rule_path"},
                            "fallback": {"from": "document_insufficient", "bounded": True, "attempts": 1},
                            "elements": extract_elements(question),
                        }}
            traced(response, trace_id, started, stages, corrections)
            conversations.put(conversation_id, request.question, response)
            return response
        # 这里不抛 422：用户会觉得"系统坏了"。改成一条正常的"暂时答不了"回答。
        response = {
            "mode": "unsupported",
            "conversation_id": conversation_id,
            "answer": (
                "这个问题要的是数据库里的事实，但按目前支持的问法还表达不了这种统计方式。"
                "可以换一种问法，例如「各国家销售额排名」「每个音乐类型有多少首歌」"
                "「客户数量是多少」；如果确实是想问文档里的口径或规定，请直接说明文档名。"
            ),
            "explanation": {
                "route": "文档结论不足 → 规则路径回退未命中 → 如实说明",
                "reason": "问题需要数据库事实，但当前问法没有对应的规则计划",
                "fallback": {"from": "document_insufficient", "bounded": True, "attempts": 1},
                "elements": extract_elements(question),
                "limitations": ["本轮未生成数据结论，不会用不相关的文档内容充数"],
            },
        }
        traced(response, trace_id, started, stages, corrections)
        conversations.put(conversation_id, request.question, response)
        return response
    response = {'mode': 'document', 'conversation_id': conversation_id, 'answer': answer,
                'explanation': {
                    'route': (f'{fallback_from} → 一次有界回退 → 文档检索' if fallback_from else
                              ('证据路由 → 文档检索 → 受控答案生成' if generation.get('provider') == 'DeepSeek'
                               else '证据路由 → 文档检索 → 原文片段展示')),
                    'retrieval': '文档分块 → BM25 混合检索 → 来源去重 → Top-K 排序',
                    'document_scope': {'source_id': request.source_id, 'single_document': bool(request.source_id)},
                    'generation': generation, 'elements': extract_elements(question), 'sources': sources,
                    **({'routing_decision': routing_decision} if routing_decision else {}),
                    **({'fallback': {'from': fallback_from, 'bounded': True, 'attempts': 1}} if fallback_from else {}),
                }}
    traced(response, trace_id, started, stages, corrections)
    conversations.put(conversation_id, request.question, response)
    return response


@app.post("/api/ask")
def ask(request: AskRequest):
    """对外接口：正常调用不带降级标记。"""
    return _ask_impl(request, None)


def _ask_impl(request: AskRequest, force_mode: "str | None" = None):
    """问数主流程。force_mode 用于开放式链路失败后降级重跑，避免把内部报错抛给用户。"""
    started = time.perf_counter()
    trace_id = uuid.uuid4().hex[:16]
    stages: dict[str, float] = {}
    question, corrections = normalize(request.question)
    question = collapse_repetition(question)
    conversation_id = conversations.session_id(request.conversation_id)
    if request.dataset_id:
        if request.source_id:
            raise HTTPException(422, "单次提问不能同时固定文档和上传数据源；请使用自动跨源问题。")
        try:
            computed = query_with_chinook(request.dataset_id, question)
        except DatasetImportError as exc:
            raise HTTPException(422, str(exc)) from exc
        response = {
            "mode": "data", "conversation_id": conversation_id,
            "answer": computed["answer"],
            "explanation": {
                **computed,
                "route": "上传数据源选择 → 独立SQLite只读挂载 → 与Chinook按国家联动 → 参数化聚合",
                "intent": "uploaded_dimension_enrichment",
                "schema_links": [
                    {"term": "上传国家", "field": "upload.Country"},
                    {"term": "客户国家", "field": "Customer.Country"},
                    {"term": "销售额", "field": "Invoice.Total"},
                ],
                "elements": extract_elements(question),
                "evidence": {"database": True, "uploaded_dataset": True, "documents": []},
            },
        }
        traced(response, trace_id, started, stages, corrections)
        conversations.put(conversation_id, request.question, response)
        return response
    # An explicit document selection is a new scoped question, not a pending
    # database reply. It must not inherit SQL routing or query another source.
    if request.source_id:
        return answer_document(request, question, conversation_id, trace_id, started, stages, corrections)
    stage_started = time.perf_counter()
    previous = conversations.get(conversation_id)
    pending_context = None
    contract_lookup_question = None
    if previous and previous.response.get("mode") == "clarification":
        pending = previous.response.get("explanation", {}).get("pending_task")
        if pending and question.strip() in {"算了", "取消", "重新开始"}:
            conversations.clear(conversation_id)
            response = {"mode": "clarification", "conversation_id": conversation_id, "answer": "已取消挂起的查询任务，可以提出一个新问题。", "explanation": {"route": "多轮状态机 → 取消挂起任务", "reason": "用户取消"}}
            traced(response, trace_id, started, stages, corrections)
            return response
        if pending:
            new_topic = re.match(r"^(?:换个问题|新问题|另一个问题)\s*[：:]\s*(.+)$", question)
            if new_topic:
                conversations.clear(conversation_id)
                previous = None
                question = new_topic.group(1).strip()
            elif _is_complete_new_question(question, pending):
                conversations.clear(conversation_id)
                previous = None
            else:
                resolved = resolve_pending_selection(pending, question)
                pending_context = {
                    "original_question": pending["original_question"],
                    "user_reply": question,
                    "resolved_slots": (resolved or {}).get("resolved_slots", pending.get("resolved_slots", {})),
                    "attempts": (resolved or {}).get("attempts", pending.get("attempts", 0)),
                    "previous_clarify": pending.get("clarify_signature"),
                    "clarify_repeats": pending.get("clarify_repeats", 0),
                }
                if resolved:
                    pending_context["resolved_slot"] = {key: resolved[key] for key in ("slot", "value", "label")}
                    question = resolved["question"]
                    contract_lookup_question = resolved["contract_lookup_question"]
                else:
                    question, contract_lookup_question = merge_pending_reply(pending, question)
    history_distance = None
    if not pending_context:
        question, previous, history_distance = select_history(question, previous)
        if history_distance is not None and previous is None:
            response = {"mode": "clarification", "conversation_id": conversation_id,
                        "answer": "指定轮次的结果已不可用。请补充对象名称或重新提出完整问题。",
                        "explanation": {"route": "短期历史引用 → 证据不可用", "requested_history_distance": history_distance}}
            traced(response, trace_id, started, stages, corrections)
            return response
    follow_up = ranking_follow_up(question, previous)
    stages["context"] = (time.perf_counter() - stage_started) * 1000
    if follow_up:
        if "error" in follow_up:
            raise HTTPException(422, follow_up["error"])
        follow_up["conversation_id"] = conversation_id
        if history_distance is not None:
            follow_up["explanation"]["context"]["history_distance"] = history_distance
        traced(follow_up, trace_id, started, stages, corrections)
        conversations.put(conversation_id, request.question, follow_up)
        return follow_up
    evidence_context = evidence_follow_up(question, previous)
    if evidence_context:
        if "error" in evidence_context:
            raise HTTPException(422, evidence_context["error"])
        prior = evidence_context["previous_response"]
        prior_explanation = prior.get("explanation", {})
        source_question = prior_explanation.get("ranking_question", evidence_context["previous_question"])
        cross_context = retrieval_context(f"{source_question} {question}", prior_explanation.get("rows", []))
        sources = search(cross_context["query"])
        if not sources:
            raise HTTPException(404, "没有找到能够解释上一轮结果的文档依据。")
        structured = prior.get("answer", "")
        generation = {"provider": "deterministic", "fallback": False}
        answer = f"上一轮结果：{structured} 文档依据：{sources[0]['snippet']}"
        if model_settings()["ready"]:
            try:
                generation = generate_grounded_answer(question, sources, structured_context=structured)
                answer = generation["answer"]
            except DeepSeekError as exc:
                generation = {"provider": "deterministic", "fallback": True, "reason": str(exc)}
        response = {"mode": "hybrid", "conversation_id": conversation_id, "answer": answer, "explanation": {
            **{key: prior_explanation[key] for key in ("intent", "sql", "sql_validation", "params", "data_source", "rows", "ranking_rows", "ranking_question", "schema_retrieval", "question_understanding") if key in prior_explanation},
            "route": "多轮指代消解 → 复用上一轮数据结果 → 文档依据检索",
            "sources": sources, "generation": generation,
            "cross_source_retrieval": cross_context,
            "context": {"previous_question": evidence_context["previous_question"], "reference": "指定历史结果" if history_distance else "上一轮结果", "history_distance": history_distance},
        }}
        traced(response, trace_id, started, stages, corrections)
        conversations.put(conversation_id, request.question, response)
        return response
    context_rewrite = scope_follow_up(question, previous)
    if context_rewrite:
        if "error" in context_rewrite:
            raise HTTPException(422, context_rewrite["error"])
        question = context_rewrite["question"]
        if history_distance is not None:
            context_rewrite["context"]["history_distance"] = history_distance
    elif not pending_context and previous and has_reference(question) and model_settings()["ready"]:
        try:
            semantic_context = resolve_reference(question, previous)
        except DeepSeekError:
            semantic_context = {"action": "clarify", "clarification_question": "无法安全确认你指的对象，请明确名称和查询条件。"}
        if semantic_context and semantic_context['action'] == 'clarify':
            response = {'mode': 'clarification', 'conversation_id': conversation_id,
                        'answer': semantic_context['clarification_question'], 'explanation': {
                            'route': '有界结果指代解析 → 不能唯一确定 → 任务悬挂',
                            'pending_task': {'original_question': request.question, 'status': 'waiting_for_clarification'},
                        }}
            traced(response, trace_id, started, stages, corrections)
            conversations.put(conversation_id, request.question, response)
            return response
        if semantic_context:
            question = semantic_context['question']
            context_rewrite = semantic_context
            if history_distance is not None:
                context_rewrite['context']['history_distance'] = history_distance
    if not question.strip():
        raise HTTPException(422, "问题不能是空白，请描述你要查询的内容。")
    # 全角数字 / 中文数字年份统一成半角，否则「２０２２年」会被当成没写年份，
    # 静默按全部历史作答（静默错答）。
    question = normalize_text(question)
    contract_question = contract_lookup_question or question
    contract_hits = relevant_semantic_contracts(contract_question)
    semantic_analysis = analyze_semantics(contract_question, semantic_contract_catalog())
    # Route explicit document questions before applying database slot policy.
    # Otherwise wording such as “报告说明大约多少名索赔人” is incorrectly
    # treated as an underspecified database count instead of a RAG question.
    routing_decision = decide_route(question)
    preliminary_mode = routing_decision['mode']
    # 能力边界：本作品只回答「数据里已经发生的事实」，不做趋势外推。
    # 不拦会掉进文档检索，拿一段口径说明当作"预测"，反而误导。
    if (re.search(r"预测|预估|预计|下个月|下季度|明年|未来", question)
            and not re.search(r"同比|增长率|增长", question)):
        response = {
            "mode": "unsupported", "conversation_id": conversation_id,
            "answer": "本演示只回答数据中已经发生的事实，不做趋势预测。"
                      "如果想看走势，可以问「2024 年每个月的销售额是多少」；"
                      "想看同比，可以问「2023 到 2024 年销售额增长率是多少」。",
            "explanation": {
                "route": "能力边界 → 不做趋势外推",
                "elements": extract_elements(question),
                "data_source": "官方 Chinook 1.4.5",
                "limitations": ["规则版不提供预测/外推能力"],
            },
        }
        traced(response, trace_id, started, stages, corrections)
        conversations.put(conversation_id, request.question, response)
        return response
    if preliminary_mode == "refused":
        raise HTTPException(status_code=403, detail=routing_decision["reason"])
    # 规则引擎能确定性回答的问句，不要再走"挑口径"的澄清。
    # 否则像「卖出了多少首歌」「哪一年销售额最高」「各个国家的听众有多少」这类
    # 已经有明确计划的问句，会被澄清策略抢先拦下（这是同一根因的另一面：
    # 计划能表达，但澄清策略不知道）。
    deterministic = supported(question) or supported(contract_question)
    clarification = (None if preliminary_mode in {"document", "calculation"} or deterministic else
                     required_clarification(contract_question, semantic_contract_catalog()))
    if clarification:
        resolved_slots = dict((pending_context or {}).get('resolved_slots') or {})
        repeated_slot = clarification['slot'] in resolved_slots
        clarification_limit = len(resolved_slots) >= 3
        if repeated_slot or clarification_limit:
            selected = resolved_slots.get(clarification['slot'], {})
            selected_text = selected.get('label') or selected.get('value') or '已选择条件'
            response = {
                'mode': 'clarification', 'conversation_id': conversation_id,
                'answer': (
                    f'已记录“{selected_text}”，但当前仍无法形成唯一且安全的查询。'
                    '请重新提出一个完整问题，并明确查询对象、统计指标和范围。'
                ),
                'explanation': {
                    'route': '多轮状态机 → 重复槽位检测 → 停止循环',
                    'reason': '同一条件已确认但再次触发，系统停止重复显示相同选项',
                    'semantic_contracts': _contracts_for_response(question, contract_hits),
                    'semantic_analysis': semantic_analysis,
                    'pending_task': {
                        'original_question': contract_question,
                        'status': 'needs_rephrase',
                        'slot': 'manual_rephrase',
                        'options': [],
                        'resolved_slots': resolved_slots,
                    },
                },
            }
            traced(response, trace_id, started, stages, corrections)
            conversations.put(conversation_id, request.question, response)
            return response
        response = {
            'mode': 'clarification', 'conversation_id': conversation_id,
            'answer': clarification['question'],
            'explanation': {
                'route': '确定性语义风险策略 → 任务悬挂',
                'reason': clarification['reason'],
                'semantic_contracts': _contracts_for_response(question, contract_hits),
                'semantic_analysis': semantic_analysis,
                'pending_task': {
                    # Persist the already-merged question so a second
                    # independent clarification slot does not discard the
                    # answer to the first one.
                    'original_question': contract_question if pending_context else request.question,
                    'status': 'waiting_for_clarification', 'slot': clarification['slot'],
                    'options': clarification.get('options', []), 'missing': clarification.get('missing', []),
                    'policy': clarification['policy'],
                    'resolved_slots': resolved_slots,
                },
            },
        }
        traced(response, trace_id, started, stages, corrections)
        conversations.put(conversation_id, request.question, response)
        return response
    elements = extract_elements(question)
    boundary = check_answerability(question)
    if boundary and preliminary_mode != "document":
        response = {
            "mode": "boundary", "conversation_id": conversation_id,
            "answer": boundary["reason"],
            "explanation": {
                "route": "Schema 可答性检查 → 缺失字段边界",
                "answerability": boundary, "elements": elements,
                "data_source": "官方 Chinook 1.4.5 Schema",
            },
        }
        traced(response, trace_id, started, stages, corrections)
        conversations.put(conversation_id, request.question, response)
        return response
    comparison = recognize_comparison(question)
    if comparison:
        stage_started = time.perf_counter()
        init_chinook()
        with ChinookSession() as session:
            computed = execute_comparison(session, comparison)
        stages['database'] = (time.perf_counter() - stage_started) * 1000
        response = {'mode':'data', 'conversation_id':conversation_id, 'answer':computed.pop('answer'),
                    'explanation':{**computed, 'route':'模块化比较意图 → 受控嵌套SQL → EXPLAIN → 只读执行',
                                   'schema_links':link(question), 'elements':elements,
                                   'data_source':'官方Chinook；金额沿用源库单位，不换算成人民币'}}
        if context_rewrite:
            response['explanation']['context'] = context_rewrite['context']
        traced(response, trace_id, started, stages, corrections)
        conversations.put(conversation_id, request.question, response)
        return response
    stage_started = time.perf_counter()
    mode = force_mode or preliminary_mode
    # 跨源判定常常只是因为句尾多了"依据是什么"。这类"数据 + 依据"的问题
    # 规则路径就能答（数据结果 + 口径卡片），不必在**离线时**判死报错：
    # 只有拿不到模型时才降级为数据库问数；有模型时仍按原设计走开放式链路。
    _stripped_for_route = _strip_evidence_clause(question)
    if mode == "hybrid" and _stripped_for_route != question and supported(_stripped_for_route):
        mode = "database"
        routing_decision = {**routing_decision,
                            "mode": "database",
                            "reason": "离线无模型：规则引擎可规划数据部分，按数据库问数作答并附口径依据"}
    stages["route"] = (time.perf_counter() - stage_started) * 1000
    if mode == "calculation":
        resolved_formula = resolve_formula_query(question)
        if resolved_formula and resolved_formula['status'] == 'clarify':
            response = {
                'mode': 'clarification', 'conversation_id': conversation_id,
                'answer': resolved_formula['question'],
                'explanation': {
                    'route': '证据路由 → 文档公式匹配 → 参数完整性检查 → 任务悬挂',
                    'reason': '公式参数不完整', 'routing_decision': routing_decision,
                    'formula': resolved_formula['formula'], 'provided_inputs': resolved_formula['inputs'],
                    'pending_task': {
                        'original_question': question if pending_context else request.question,
                        'status': 'waiting_for_clarification', 'slot': 'formula_inputs',
                          'resolved_slots': (pending_context or {}).get('resolved_slots', {}),
                        'missing': resolved_formula['missing'],
                    },
                },
            }
            traced(response, trace_id, started, stages, corrections)
            conversations.put(conversation_id, request.question, response)
            return response
        if resolved_formula and resolved_formula['status'] == 'error':
            raise HTTPException(422, resolved_formula['reason'])
        # Compatibility for the original fixed net-sales recognizer.
        formula = resolved_formula or recognize(question)
        if not formula:
            raise HTTPException(422, '公式已识别，但参数无法安全绑定。')
        formula_name = formula.get('formula', {}).get('name') if isinstance(formula.get('formula'), dict) else formula.get('name', '净销售额')
        formula_record = formula.get('formula') if isinstance(formula.get('formula'), dict) else None
        sources = ([{
            'dataset': '可信业务文档', 'document': formula_record['document'],
            'page': formula_record.get('page'), 'sha256': formula_record.get('sha256'),
            'snippet': formula_record.get('original_text', formula_record.get('expression', '')),
            'evidence_type': 'document_formula', 'citation_id': 'DOC1',
        }] if formula_record else search(f"{formula_name} 计算公式", limit=1))
        result = formula['result']
        rendered_result = f"{Decimal(str(result)):.2f}"
        unit = formula.get('unit', '元')
        response = {
            "mode": mode,
            "conversation_id": conversation_id,
            "answer": f"按文档公式计算，{formula_name}为 {rendered_result}{unit}。",
            "explanation": {
                "route": "证据路由 → 文档公式匹配 → 参数绑定 → Decimal受控计算 → 来源溯源",
                "formula": formula,
                "elements": elements,
                "sources": sources,
                "routing_decision": routing_decision,
            },
        }
        if resolved_context := _resolved_context(context_rewrite, pending_context):
            response["explanation"]["context"] = resolved_context
        traced(response, trace_id, started, stages, corrections)
        conversations.put(conversation_id, request.question, response)
        return response
    if mode == "hybrid":
        deterministic_hybrid = ("2024" in question or any(region in question for region in ("华东", "华南", "华北"))) and any(word in question for word in ("销售额", "金额", "退款"))
        # 跨源问题（同时要数据 + 文档依据）在离线时不能走下面的确定性分支：
        # 那条分支固定查本地经营样例库（sales_records），拿它回答 Chinook 的问题
        # 会给出错误答案（实测把 USA 523.06 答成 Brazil 8.91）。宁可如实报不支持，
        # 也不能返回一个错的数字。
        if not deterministic_hybrid and not model_settings()["ready"]:
            raise HTTPException(
                422,
                "这条跨源问题同时要数据库结果和文档依据，需要开放式 NL2SQL。"
                "双击包里的「配置DeepSeek.bat」填入 API Key 即可接入（会写入 backend/.env 并校验）；"
                "离线时也可以拆开问：先问「销售额最高的国家是哪个」，再问「销售额的口径是什么」。",
            )
        if not deterministic_hybrid:
            try:
                _plan_started = time.perf_counter()
                open_plan, schema_retrieval = generate_open_plan(question)
                stages["open_planning"] = (time.perf_counter() - _plan_started) * 1000
                if open_plan["action"] == "clarify":
                    if _clarification_rounds(pending_context) >= 3:
                        raise HTTPException(
                            422,
                            "已连续澄清多次仍无法确定统计口径。请直接用完整问法，"
                            "例如「音乐商店总销售额是多少？」「各音乐类型销售额排名」。",
                        )
                    _signature = _clarify_signature(
                        open_plan.get("pending_slot", "open_query"),
                        open_plan.get("clarification_options", []))
                    if _repeated_clarification(pending_context, _signature):
                        raise HTTPException(
                            422,
                            "刚才已经问过同一个问题，再选一次也不会得到不同结果。"
                            "请直接换一种完整问法，例如「各国家销售额排名」「各音乐类型销售额排名」"
                            "或「音乐商店总销售额是多少？」。",
                        )
                    response = {
                        "mode": "clarification", "conversation_id": conversation_id,
                        "answer": open_plan.get("clarification_question") or "请补充跨源查询的统计口径。",
                        "explanation": {
                            "route": "跨源规划 → 风险分级澄清 → 任务悬挂",
                            "schema_retrieval": schema_retrieval,
                            "assumptions": open_plan.get("assumptions", []),
                            "semantic_resolution": open_plan.get("semantic_resolution"),
                            "pending_task": {"original_question": question if pending_context else request.question, "status": "waiting_for_clarification", "slot": open_plan.get("pending_slot", "open_query"), "options": open_plan.get("clarification_options", []), "resolved_slots": (pending_context or {}).get("resolved_slots", {}), "attempts": (pending_context or {}).get("attempts", 0), "clarify_signature": _signature},
                        },
                    }
                    traced(response, trace_id, started, stages, corrections)
                    conversations.put(conversation_id, request.question, response)
                    return response
                if open_plan["action"] != "query":
                    raise HTTPException(422, open_plan.get("clarification_question") or "跨源查询条件不完整。")
                used = {name.lower() for name in open_plan.get("used_tables", [])}
                local_only = used and used <= {"sales_records"}
                if not local_only:
                    init_chinook()
                with (SessionLocal() if local_only else ChinookSession()) as session:
                    rows, sql_validation = execute_open_plan(session, open_plan)
                data_answer = render_open_rows(rows, open_plan.get("answer_prefix") or "查询结果")
                source_kind = 'local_demo' if local_only else 'Chinook'
                assumptions = list(open_plan.get('assumptions', []))
                time_assumption = default_time_assumption(question, source_kind)
                if time_assumption and time_assumption not in assumptions:
                    assumptions.append(time_assumption)
                    data_answer = f'{data_answer} {time_assumption}'
                cross_context = retrieval_context(question, rows)
                from .cross_source import qualified_sources
                sources = qualified_sources(search(cross_context["query"]), cross_context, contract_hits)
                if sources:
                    try:
                        generated = generate_grounded_answer(question, sources, structured_context=data_answer)
                        answer = generated['answer']
                    except DeepSeekError as exc:
                        generated = {'provider': 'deterministic', 'fallback': True, 'reason': str(exc)}
                        answer = f"{data_answer} 文档依据：{sources[0]['snippet']}"
                else:
                    generated = {'provider': 'deterministic', 'fallback': False, 'reason': '未找到达到相关性门槛的额外文档'}
                    answer = f'{data_answer} 本题依据为数据库结果与 Schema 关系，没有合格的额外文档依据。'
                open_consistency = validate_hybrid_consistency(
                    open_plan["sql"], open_plan.get("intent", "open_hybrid_query"), contract_hits, sources
                )
                if open_consistency["status"] != "passed":
                    raise HTTPException(422, "文档口径与SQL实现不一致，已阻止返回可能错误的混合答案。")
                response = {"mode": "hybrid", "conversation_id": conversation_id, "answer": answer, "explanation": {
                    "route": "开放式 Schema Linking → 多表 SQL → 文档语义重排 → 证据约束跨源生成",
                    "intent": open_plan.get("intent", "open_hybrid_query"), "question_understanding": open_plan.get("question_understanding", {}),
                    "assumptions": assumptions, "schema_retrieval": schema_retrieval,
                    "schema_links": [{"term": field, "field": field, "meaning": "模型从候选 Schema 中选择"} for field in open_plan.get("used_fields", [])],
                    "sql": open_plan["sql"], "sql_validation": sql_validation, "params": open_plan["params"], "rows": rows,
                    "condition_coverage": _condition_coverage(question, open_plan["sql"], open_plan["params"]),
                    "data_source": "自建经营样例" if local_only else "官方 Chinook 1.4.5", "sources": sources, "generation": generated,
                    "evidence": {'database': True, 'schema': True, 'metric_contracts': _contracts_for_response(question, contract_hits, not local_only), 'documents': sources},
                    "cross_source_retrieval": cross_context,
                    "task_graph": hybrid_task_graph(question, data_first=not bool(contract_hits), formula_from_document=any(item.get('formula') for item in contract_hits)),
                    "consistency_validation": open_consistency,
                    "ranking_question": question,
                    **({"context": resolved_context} if (resolved_context := _resolved_context(context_rewrite, pending_context)) else {}),
                }}
                traced(response, trace_id, started, stages, corrections)
                conversations.put(conversation_id, request.question, response)
                return response
            except HTTPException:
                raise
            except (DeepSeekError, ValueError, KeyError, TypeError) as exc:
                # 开放式链路失败时不要把内部报错抛给用户：先退回到能确定的部分。
                if force_mode is None:
                    target = "database" if supported(question) else "document"
                    try:
                        fallback = _ask_impl(request, target)
                    except Exception:  # noqa: BLE001 - 降级也失败才如实说明
                        fallback = None
                    if fallback is not None:
                        _annotate_fallback(fallback, target)
                        return fallback
                return _unsupported_response(trace_id, started, stages, corrections,
                                             conversation_id, request.question)
        sql_plan = plan(question)
        semantic_validation = _validate_semantic_plan(elements, sql_plan)
        stage_started = time.perf_counter()
        with SessionLocal() as session:
            data_answer, rows = execute(session, sql_plan)
        stages["database"] = (time.perf_counter() - stage_started) * 1000
        stage_started = time.perf_counter()
        cross_context = retrieval_context(question, rows)
        from .cross_source import qualified_sources
        sources = qualified_sources(search(cross_context["query"]), cross_context, contract_hits)
        stages["retrieval"] = (time.perf_counter() - stage_started) * 1000
        if not sources:
            raise HTTPException(404, "数据库查询成功，但没有找到达到相关性门槛的口径文档；不会使用无关文档补足答案。")
        consistency = validate_hybrid_consistency(sql_plan.sql, sql_plan.intent, contract_hits, sources)
        if consistency["status"] != "passed":
            raise HTTPException(422, "文档口径与SQL实现不一致，已阻止返回可能错误的混合答案。")
        answer = f"{data_answer} 口径依据：{sources[0]['snippet']}"
        generation = {"provider": "deterministic", "fallback": False}
        if model_settings()["ready"]:
            try:
                generated = generate_grounded_answer(question, sources, structured_context=data_answer)
                answer = generated["answer"]
                generation = generated
            except DeepSeekError as exc:
                generation = {"provider": "deterministic", "fallback": True, "reason": str(exc)}
        response = {
            "mode": mode,
            "conversation_id": conversation_id,
            "answer": answer,
            "explanation": {
                "route": "结构化数据问数 → 文档检索 → 跨源合并",
                "intent": sql_plan.intent,
                "question_understanding": sql_plan.semantic_slots,
                "schema_links": link(question),
                "elements": elements,
                "sql": sql_plan.sql,
                "sql_validation": sql_plan.execution_info,
                "semantic_validation": semantic_validation,
                "params": sql_plan.params,
                "data_source": "sales_records（自建经营销售样例）",
                "rows": rows,
                "retrieval": "文档分块 → BM25 混合检索 → 来源去重 → Top-K 排序",
                "generation": generation,
                "sources": sources,
                "cross_source_retrieval": cross_context,
                "task_graph": hybrid_task_graph(question),
                "consistency_validation": consistency,
                "routing_decision": routing_decision,
            },
        }
        if resolved_context := _resolved_context(context_rewrite, pending_context):
            response["explanation"]["context"] = resolved_context
        traced(response, trace_id, started, stages, corrections)
        conversations.put(conversation_id, request.question, response)
        return response
    if mode == "document":
        return answer_document(request, question, conversation_id, trace_id, started, stages, corrections,
                               prefetched_sources=routing_decision.get('sources'), routing_decision=routing_decision)
    if not supported(question):
        if not model_settings()["ready"]:
            # 缺信息 ≠ 不支持：指标/口径歧义这类问题可以离线澄清
            # （候选项来自契约目录，不依赖模型），比直接 422 有用得多。
            offline_clarification = required_clarification(contract_question,
                                                           semantic_contract_catalog())
            if offline_clarification:
                resolved_slots = dict((pending_context or {}).get('resolved_slots') or {})
                response = {
                    'mode': 'clarification', 'conversation_id': conversation_id,
                    'answer': offline_clarification['question'],
                    'explanation': {
                        'route': '确定性语义风险策略 → 任务悬挂（离线可用）',
                        'reason': offline_clarification['reason'],
                        'semantic_contracts': _contracts_for_response(question, contract_hits),
                        'semantic_analysis': analyze_semantics(contract_question,
                                                               semantic_contract_catalog()),
                        'pending_task': {
                            'original_question': contract_question if pending_context else request.question,
                            'status': 'waiting_for_clarification',
                            'slot': offline_clarification['slot'],
                            'options': offline_clarification.get('options', []),
                            'missing': offline_clarification.get('missing', []),
                            'policy': offline_clarification['policy'],
                            'resolved_slots': resolved_slots,
                        },
                    },
                }
                traced(response, trace_id, started, stages, corrections)
                conversations.put(conversation_id, request.question, response)
                return response
            raise HTTPException(422, "当前规则版尚不支持这个问题或筛选条件；启用 DeepSeek 后可尝试开放式 Schema 约束问数。可尝试：客户数量是多少？消费最高的客户是谁？各国家销售额排名。")
        try:
            _plan_started = time.perf_counter()
            open_plan, schema_retrieval = generate_open_plan(question)
            stages["open_planning"] = (time.perf_counter() - _plan_started) * 1000
            if open_plan["action"] == "clarify":
                # 澄清次数上限：已经在这个会话里澄清过 ≥2 次仍然拿不到确定口径，
                # 再问同样的选择题就是死循环（用户点选 → 又歧义 → 又点选）。
                # 这里改为明确告知无法自动消解，并给出可执行的问法。
                if _clarification_rounds(pending_context) >= 3:
                    raise HTTPException(
                        422,
                        "已连续澄清多次仍无法确定统计口径。请直接用完整问法，"
                        "例如「音乐商店总销售额是多少？」「各音乐类型销售额排名」"
                        "「各国家销售额排名」或「客户数量是多少？」。",
                    )
                _signature = _clarify_signature(
                    open_plan.get("pending_slot", "open_query"),
                    open_plan.get("clarification_options", []))
                if _repeated_clarification(pending_context, _signature):
                    raise HTTPException(
                        422,
                        "刚才已经问过同一个问题，再选一次也不会得到不同结果。"
                        "请直接换一种完整问法，例如「各国家销售额排名」「各音乐类型销售额排名」"
                        "或「音乐商店总销售额是多少？」。",
                    )
                response = {
                    "mode": "clarification", "conversation_id": conversation_id,
                    "answer": open_plan.get("clarification_question") or "这个问题存在多种统计口径，请补充说明。",
                    "explanation": {
                        "route": "DeepSeek 语义解析 → 风险分级澄清 → 任务悬挂",
                        "reason": "不同解释可能改变查询结果",
                        "assumptions": open_plan.get("assumptions", []),
                        "schema_retrieval": schema_retrieval,
                        "semantic_resolution": open_plan.get("semantic_resolution"),
                        "pending_task": {"original_question": question if pending_context else request.question, "status": "waiting_for_clarification", "slot": open_plan.get("pending_slot", "open_query"), "options": open_plan.get("clarification_options", []), "resolved_slots": (pending_context or {}).get("resolved_slots", {}), "attempts": (pending_context or {}).get("attempts", 0), "clarify_signature": _signature},
                    },
                }
                traced(response, trace_id, started, stages, corrections)
                conversations.put(conversation_id, request.question, response)
                return response
            if open_plan["action"] == "unsupported":
                if routing_decision['channels']['document']['answerable']:
                    return answer_document(request, question, conversation_id, trace_id, started, stages, corrections,
                                           prefetched_sources=routing_decision['sources'], routing_decision=routing_decision,
                                           fallback_from='数据库规划不可答')
                raise HTTPException(422, open_plan.get("clarification_question") or "当前数据库没有回答该问题所需的数据。")
            used = {name.lower() for name in open_plan.get("used_tables", [])}
            local_only = used and used <= {"sales_records"}
            if not local_only:
                init_chinook()
            with (SessionLocal() if local_only else ChinookSession()) as session:
                rows, sql_validation = execute_open_plan(session, open_plan)
            answer = render_open_rows(rows, open_plan.get("answer_prefix") or "查询结果")
            source_kind = 'local_demo' if local_only else 'Chinook'
            assumptions = list(open_plan.get('assumptions', []))
            time_assumption = default_time_assumption(question, source_kind)
            if time_assumption and time_assumption not in assumptions:
                assumptions.append(time_assumption)
                answer = f'{answer} {time_assumption}'
            response = {
                "mode": "data", "conversation_id": conversation_id, "answer": answer,
                "explanation": {
                    "route": "DeepSeek 语义解析 → 分层 Schema 召回 → 查询计划 → EXPLAIN → 只读执行",
                    "intent": open_plan.get("intent", "open_query"),
                    "question_understanding": open_plan.get("question_understanding", {}),
                    "assumptions": assumptions,
                    "schema_retrieval": schema_retrieval,
                    "schema_links": [{"term": field, "field": field, "meaning": "模型从候选 Schema 中选择"} for field in open_plan.get("used_fields", [])],
                    "semantic_validation": {"status": "passed", "checks": [*open_plan.get("semantic_checks", []), "只读语句", "EXPLAIN 通过"]},
                    "sql": open_plan["sql"], "sql_validation": sql_validation,
                    "params": open_plan["params"],
                    "condition_coverage": _condition_coverage(question, open_plan["sql"], open_plan["params"]),
                    "data_source": "自建经营样例" if local_only else "官方 Chinook 1.4.5",
                    "rows": rows,
                    "evidence": {'database': True, 'schema': True, 'metric_contracts': _contracts_for_response(question, contract_hits, not local_only), 'documents': []},
                    "ranking_question": question,
                    **({"context": resolved_context} if (resolved_context := _resolved_context(context_rewrite, pending_context)) else {}),
                },
            }
            traced(response, trace_id, started, stages, corrections)
            conversations.put(conversation_id, request.question, response)
            return response
        except HTTPException:
            raise
        except (DeepSeekError, ValueError, KeyError, TypeError) as exc:
            if force_mode is None:
                try:
                    fallback = _ask_impl(request, "document")
                except Exception:  # noqa: BLE001
                    fallback = None
                if fallback is not None:
                    _annotate_fallback(fallback, "document")
                    return fallback
            return _unsupported_response(trace_id, started, stages, corrections,
                                         conversation_id, request.question)
    contract_default_scope = next((item.get('default_time_scope') for item in contract_hits if item.get('default_time_scope')), None)
    if needs_clarification(question) and not contract_default_scope:
        # 同一句歧义问题反复提出（用户始终没补充统计范围）时，最多澄清两次；
        # 之后明确给出格式要求并结束挂起，避免"问十次答十次同一句"。
        signature = "time_scope|聚合问数缺少统计范围"
        repeats = int((pending_context or {}).get("clarify_repeats") or 0)
        if (pending_context or {}).get("previous_clarify") == signature:
            repeats += 1
        if repeats >= 2:
            conversations.clear(conversation_id)
            response = {
                "mode": "unsupported",
                "conversation_id": conversation_id,
                "answer": ("这个问题已经澄清过两次，仍然缺时间范围或区域。"
                           "请直接在问句里写明，例如「2024 年总销售额是多少」"
                           "或「华东区 2024 年销售额是多少」。"),
                "explanation": {
                    "route": "主动澄清 → 重复检测 → 结束挂起",
                    "reason": "同一歧义问题连续追问，未补充统计范围",
                    "clarification_repeats": repeats,
                    "suggestions": ["2024 年总销售额是多少", "华东区 2024 年销售额是多少"],
                },
            }
            traced(response, trace_id, started, stages, corrections)
            conversations.put(conversation_id, request.question, response)
            return response
        response = {
            "mode": "clarification",
            "conversation_id": conversation_id,
            "answer": "为保证统计结果准确，请补充时间范围或区域，例如“2024 年总销售额是多少？”或“华东区 2024 年销售额是多少？”。",
            "explanation": {"route": "主动澄清 → 任务悬挂", "reason": "聚合问数缺少统计范围", "schema_links": link(question), "elements": elements, "pending_task": {"original_question": request.question, "status": "waiting_for_clarification", "clarify_signature": signature, "clarify_repeats": repeats}},
        }
        traced(response, trace_id, started, stages, corrections)
        conversations.put(conversation_id, request.question, response)
        return response
    sql_plan = plan(question)
    # 计划覆盖率不变量：问题里断言的国家/年份/区域/音乐类型/维度，必须真的进了
    # 这条计划。否则宁可拒绝，也不许"少一个筛选条件照样给个数"。
    residual = plan_coverage_missing(question, sql_plan)
    if residual:
        raise HTTPException(
            422,
            "当前规则版尚不支持这些条件：" + "、".join(residual) +
            "。请去掉它们，或改用支持的问法（例如「各国家销售额排名」「各音乐类型销售额排名」"
            "「2024年每个月的销售额是多少」）。",
        )
    semantic_validation = _validate_semantic_plan(elements, sql_plan)
    music = sql_plan.intent in MUSIC_INTENTS
    if music:
        init_chinook()
    stage_started = time.perf_counter()
    with (ChinookSession() if music else SessionLocal()) as session:
        answer, rows = execute(session, sql_plan)
    stages["database"] = (time.perf_counter() - stage_started) * 1000
    source = "sales_records（自建经营销售样例）"
    if sql_plan.intent in MUSIC_INTENTS:
        source = "官方 Chinook 1.4.5 数字媒体商店示例数据库（全部历史记录；非真实企业数据）"
    source_kind = 'Chinook' if music else 'local_demo'
    assumptions = []
    time_assumption = default_time_assumption(question, source_kind)
    if time_assumption:
        assumptions.append(time_assumption)
        if time_assumption not in answer:
            answer = f'{answer} {time_assumption}'
    response = {"mode": mode, "conversation_id": conversation_id, "answer": answer, "explanation": {"route": "结构化数据问数", "intent": sql_plan.intent, "question_understanding": sql_plan.semantic_slots, "schema_links": link(question), "elements": elements, "semantic_validation": semantic_validation, "sql": sql_plan.sql, "sql_validation": sql_plan.execution_info, "params": sql_plan.params, "data_source": source, "rows": rows, "assumptions": assumptions, "semantic_contracts": _contracts_for_response(question, contract_hits, sql_plan.intent in MUSIC_INTENTS), "semantic_analysis": semantic_analysis, "evidence": {"database": True, "schema": True, "metric_contracts": _contracts_for_response(question, contract_hits, sql_plan.intent in MUSIC_INTENTS), "documents": []}}}
    metric = sql_plan.semantic_slots.get("metric") if isinstance(sql_plan.semantic_slots, dict) else None
    chart = build_chart(sql_plan.intent, question, list(rows[0].keys()) if rows else [], rows, metric)
    if chart:
        response["explanation"]["chart"] = chart
    if resolved_context := _resolved_context(context_rewrite, pending_context):
        response["explanation"]["context"] = resolved_context
    # 场景要求："错别字要在回答里展示原词、改写词与纠正原因"。
    # 系统对「未客户」这类输入是靠实体子串容错命中的（并没有真的改写），
    # 这里把"识别依据"如实记下来——纯附加字段，不改变任何答案与状态码。
    traced(response, trace_id, started, stages, corrections)
    # 注意：必须放在 traced() 之后，因为 traced 会用 corrections 覆写 normalization。
    if not response["explanation"].get("normalization"):
        note = surface_tolerance(question)
        if note:
            response["explanation"]["normalization"] = [note]
            bundle = response["explanation"].get("evidence_bundle")
            if isinstance(bundle, dict):
                bundle["limitations"] = [*bundle.get("limitations", []), note["reason"]]
    conversations.put(conversation_id, request.question, response)
    return response
