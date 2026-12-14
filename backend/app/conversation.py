"""Small, bounded conversation memory for explicit follow-up questions."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from threading import Lock
from pathlib import Path
import json
import threading
import os
import re
import time
import uuid


ORDINALS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
RANKING_INTENTS = {"regional_ranking", "country_sales", "genre_revenue"}
REGION_FOLLOW_UP = re.compile(r"^(?:那|那么|换成|改成|再看)?(华东|华南|华北)(?:区)?(?:呢|怎么样)?[？?。]?$")
COUNTRY_FOLLOW_UP = re.compile(r"^(?:那|那么|换成|改成|再看)?(美国|加拿大|巴西|法国|德国|英国)(?:呢|怎么样)?[？?。]?$")


@dataclass
class ConversationTurn:
    question: str
    response: dict
    touched_at: float
    history: list[dict] = field(default_factory=list)


def _slim_response(response: dict) -> dict:
    """历史快照只保留"下一轮可能用到"的部分，去掉体积大且可重建的证据包。"""
    slim = deepcopy(response) if isinstance(response, dict) else {"mode": "unavailable"}
    explanation = slim.get("explanation")
    if isinstance(explanation, dict):
        for heavy in ("evidence_bundle", "trace", "cross_source_retrieval", "task_graph"):
            explanation.pop(heavy, None)
    return slim


class ConversationStore:
    def __init__(self, ttl_seconds: int = 1800, max_sessions: int = 100, path: Path | None = None,
                 save_interval_seconds: float | None = None):
        self.ttl_seconds = ttl_seconds
        self.max_sessions = max_sessions
        self._items: dict[str, ConversationTurn] = {}
        self._lock = Lock()
        self._path = path
        # 合并写：会话文件会随对话增长，每次都整份重写会线性变慢
        # （实测 100 个会话 / 678KB 时 put() 要 16.5ms）。这里改成
        # 内存立即生效、落盘按间隔合并；带挂起任务的轮次仍然同步落盘。
        # 默认 0 表示保持原有的"同步落盘"语义（测试与单次脚本依赖这一点），
        # 生产用的全局实例在文件末尾显式开启合并写。
        self.save_interval_seconds = max(0.0, save_interval_seconds or 0.0)
        self._dirty = False
        self._flush_thread: threading.Thread | None = None
        if self._path is not None:
            self._load()

    def _load(self) -> None:
        if self._path is None:
            return
        if not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            now = time.time()
            for session_id, item in raw.items():
                history = item.get("history", [])
                if not isinstance(history, list) or any(not isinstance(entry, dict) or not isinstance(entry.get("response"), dict) or not isinstance(entry.get("question"), str) for entry in history):
                    history = []
                turn = ConversationTurn(item["question"], item["response"], float(item["touched_at"]), history[-5:])
                if now - turn.touched_at <= self.ttl_seconds:
                    self._items[session_id] = turn
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            self._items = {}

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_name(f"{self._path.name}.{uuid.uuid4().hex}.tmp")
        payload = {key: {"question": value.question, "response": value.response, "touched_at": value.touched_at, "history": value.history} for key, value in self._items.items()}
        try:
            temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            for attempt in range(3):
                try:
                    temporary.replace(self._path)
                    break
                except PermissionError:
                    if attempt == 2:
                        raise
                    time.sleep(0.02 * (attempt + 1))
        finally:
            if temporary.exists():
                temporary.unlink(missing_ok=True)

    def session_id(self, requested: str | None) -> str:
        if requested and re.fullmatch(r"[A-Za-z0-9_-]{8,64}", requested):
            return requested
        return uuid.uuid4().hex

    def get(self, session_id: str) -> ConversationTurn | None:
        now = time.time()
        with self._lock:
            self._expire(now)
            turn = self._items.get(session_id)
            return deepcopy(turn) if turn else None

    def put(self, session_id: str, question: str, response: dict) -> None:
        now = time.time()
        with self._lock:
            self._expire(now)
            if len(self._items) >= self.max_sessions and session_id not in self._items:
                oldest = min(self._items, key=lambda key: self._items[key].touched_at)
                self._items.pop(oldest, None)
            previous = self._items.get(session_id)
            history = deepcopy(previous.history) if previous else []
            if previous:
                snapshot = {"question": previous.question,
                            "response": _slim_response(previous.response)}
                # Oversized responses retain their position but not executable evidence.
                if len(json.dumps(snapshot, ensure_ascii=False, default=str)) > 64000:
                    snapshot["response"] = {"mode": "unavailable", "explanation": {"reason": "历史结果超出短期记忆上限"}}
                history.append(snapshot)
            self._items[session_id] = ConversationTurn(question, deepcopy(response), now, history[-5:])
            # 挂起澄清必须立刻落盘（重启/刷新后要能继续回答这个槽位）；
            # 其余轮次合并写，避免每次请求都重写整份文件。
            pending = bool((response.get("explanation") or {}).get("pending_task"))
            self._persist(force=pending)

    def clear(self, session_id: str) -> None:
        with self._lock:
            self._items.pop(session_id, None)
            self._persist(force=True)

    def _persist(self, *, force: bool = False) -> None:
        """按间隔合并落盘；force=True 时立即写（例如有挂起澄清）。"""
        if self._path is None:
            return
        if force or self.save_interval_seconds <= 0:
            self._dirty = False
            self._save()
            return
        self._dirty = True
        if self._flush_thread is None or not self._flush_thread.is_alive():
            self._start_flusher()

    def _start_flusher(self) -> None:
        def run() -> None:
            interval = max(0.05, self.save_interval_seconds / 2)
            idle = 0
            while True:
                time.sleep(interval)
                with self._lock:
                    if not self._dirty:
                        idle += 1
                        if idle >= 4:
                            return
                        continue
                    idle = 0
                    self._dirty = False
                    try:
                        self._save()
                    except Exception:  # noqa: BLE001 - 合并写失败不应影响请求
                        self._dirty = True
                        return

        self._flush_thread = threading.Thread(target=run, name="conversation-flush", daemon=True)
        self._flush_thread.start()

    def flush(self) -> None:
        """把内存里待写的数据立即落盘（关停时调用）。"""
        with self._lock:
            if self._dirty:
                self._dirty = False
                self._save()

    def _expire(self, now: float) -> None:
        expired = [key for key, value in self._items.items() if now - value.touched_at > self.ttl_seconds]
        for key in expired:
            self._items.pop(key, None)


def select_history(question: str, latest: ConversationTurn | None) -> tuple[str, ConversationTurn | None, int | None]:
    """Explicit backward selection only; never silently search unrelated topics."""
    match = re.match(r"^\s*(上上轮|倒数第([一二三四五六七八九十]|\d{1,2})轮)\s*[，,:：]?\s*(.+)$", question)
    if not match:
        return question, latest, None
    token = match.group(2)
    distance = 2 if match.group(1) == "上上轮" else int(token) if token.isdigit() else ORDINALS[token]
    selected = None
    if latest and distance == 1:
        selected = latest
    elif latest and 2 <= distance <= len(latest.history) + 1:
        item = latest.history[-(distance - 1)]
        if item["response"].get("mode") != "unavailable":
            selected = ConversationTurn(item["question"], deepcopy(item["response"]), latest.touched_at)
    return match.group(3), selected, distance


def _normalized_option(value: object) -> str:
    return re.sub(r"[\s？?。！!，,]", "", str(value or "")).lower()


def _selected_option(pending: dict, reply: str) -> dict | None:
    normalized_reply = _normalized_option(reply)
    return next((
        option for option in (pending.get("options") or [])
        if normalized_reply in {
            _normalized_option(option.get("label")),
            _normalized_option(option.get("value")),
        }
    ), None)


def _scope_prefix(question: str) -> str:
    """Keep explicit filters when a clarification option binds one slot."""
    parts: list[str] = []
    year = re.search(r"(?<!\d)((?:18|19|20|21)\d{2})\s*年?", question)
    if year:
        parts.append(f"{year.group(1)}年")
    for value in ("华东", "华南", "华北", "美国", "加拿大", "巴西", "法国", "德国", "英国"):
        if value in question:
            parts.append(value)
    return "".join(parts)


# 澄清选项里的指标 value → 一条确定能被规则引擎执行的问句。
# 没有映射时会退化成「{label}是多少」，可能被路由到开放式检索而答不出。
METRIC_QUESTIONS = {
    "count_customer": "客户数量是多少？",
    "count_invoice": "音乐商店订单数量",
    "count_invoiceline": "订单明细数量是多少",
    "count_album": "专辑数量是多少",
    "count_track": "曲目数量是多少",
    "count_employee": "共有几位员工",
    "count_playlist": "总共有多少个播放列表",
    "sales_revenue": "音乐商店总销售额是多少？",
    "net_sales": "销售额是多少？",
    "sales_volume": "购买数量是多少",
    # 行级（曲目维度）销售收入 = SUM(UnitPrice*Quantity)，在本库与发票合计完全一致
    # （已核对 412 张发票 Total == SUM(明细)，0 处不一致），因此可直接用总销售额问句。
    "line_sales_revenue": "音乐商店总销售额是多少？",
}


def resolve_pending_selection(pending: dict, reply: str) -> dict | None:
    """Bind a displayed choice to a structured slot without losing filters."""
    option = _selected_option(pending, reply)
    if not option:
        return None
    original = str(pending.get("original_question", "")).strip()
    slot = str(pending.get("slot") or "unknown")
    value = str(option.get("value") or reply).strip()
    label = str(option.get("label") or reply).strip()
    resolved_slots = deepcopy(pending.get("resolved_slots") or {})
    resolved_slots[slot] = {"value": value, "label": label}
    # 同一个槽位可能被反复消解（覆盖自身），所以另记一个"尝试次数"，
    # 用它给澄清封顶：超过上限就不再问选择题，直接告知无法自动消解。
    attempts = int(pending.get("attempts") or 0) + 1
    scope = _scope_prefix(original)

    if slot == "count_entity":
        question = f"{scope}{label}数量是多少？"
    elif slot == "metric" and not re.search(r"排名|排行|最高|最低|最喜欢|偏好", original):
        # 指标选择：无论计数类（count_customer）还是金额/数量类（sales_volume、
        # sales_revenue…），都要变成一条自足的问句。
        # 原来只处理 count_*，其余会落到末尾的字符串拼接，
        # 而拼接后原问题里的歧义词仍在，导致"点选 → 还是一样的问题"的死循环。
        # 常见指标优先用它有把握被执行的标准问句，避免退化成开放式检索。
        mapped = METRIC_QUESTIONS.get(value)
        # 只有在问题本身没带范围（国家/年份/区域）时才用标准问句；
        # 否则会像「美国客户消费额」那样把「美国」丢掉，答成全库销售额。
        if mapped and not scope:
            question = mapped
        elif scope:
            # 带范围时，用"范围 + 规则引擎认得的句式"，否则会退化到文档检索。
            if value in ("sales_revenue", "net_sales", "line_sales_revenue"):
                question = f"{scope}销售额是多少？"
            elif value in ("count_customer", "customer_count"):
                question = f"{scope}客户数量是多少？"
            else:
                question = f"{scope}{label}是多少？"
        else:
            question = f"{label}是多少？"
    elif slot == "ranking_dimension":
        base = re.sub(r"[？?。]+$", "", original)
        question = base if label in base else f"{base}，按{label}排名？"
    elif slot == "semantic_contract_source":
        question = original
    else:
        question = f"{original}；补充条件：{label}"

    lookup = f"{original}；采用来源：{label}" if slot == "semantic_contract_source" else question
    return {
        "slot": slot,
        "value": value,
        "label": label,
        "question": question,
        "contract_lookup_question": lookup,
        "resolved_slots": resolved_slots,
        "attempts": attempts,
    }


def merge_pending_reply(pending: dict, reply: str) -> tuple[str, str]:
    """Return executable question and provenance-aware contract lookup text."""
    original = str(pending.get("original_question", "")).strip()
    resolved = resolve_pending_selection(pending, reply)
    if resolved:
        return resolved["question"], resolved["contract_lookup_question"]
    if pending.get("slot") == "semantic_contract_source":
        return original, f"{original}；采用来源：{reply.strip()}"
    merged = f"{original}；补充条件：{reply.strip()}"
    return merged, merged


def requested_rank(question: str) -> int | None:
    normalized = re.sub(r"[\s？?。！!]", "", question)
    match = re.fullmatch(r"(?:那|那么|再看|请问)?第([一二三四五六七八九十]|\d{1,2})名(?:呢|是(?:谁|什么))?", normalized)
    if not match:
        return None
    value = match.group(1)
    return int(value) if value.isdigit() else ORDINALS[value]


def ranking_follow_up(question: str, previous: ConversationTurn | None) -> dict | None:
    rank = requested_rank(question)
    if rank is None:
        return None
    if not previous:
        return {"error": "这是一句追问，但当前没有上一轮排名结果。请先问一个排名问题，例如“各国家销售额排名”。"}
    explanation = previous.response.get("explanation", {})
    intent = explanation.get("intent")
    rows = explanation.get("ranking_rows", explanation.get("rows", []))
    understanding = explanation.get("question_understanding", {})
    operation = str(understanding.get("operation", "")).lower()
    open_ranking = bool(explanation.get("schema_retrieval")) and ("排名" in previous.question or any(word in operation for word in ("rank", "top", "sort")))
    if (intent not in RANKING_INTENTS and not open_ranking) or not rows:
        return {"error": "上一轮不是可继续追问的排名结果，请先问一个排名问题。"}
    if rank < 1 or rank > len(rows):
        return {"error": f"上一轮排名只有 {len(rows)} 条，无法查看第 {rank} 名。"}
    row = rows[rank - 1]
    if intent == "regional_ranking":
        answer = f"第 {rank} 名是{row['region']}，净销售额为 {row['net_sales']:.2f} 元。"
    elif intent == "country_sales":
        answer = f"第 {rank} 名是 {row['country']}，销售额为 {row['total']:.2f}。"
    elif intent == "genre_revenue":
        answer = f"第 {rank} 名是 {row['genre']}，销售额为 {row['revenue']:.2f}。"
    else:
        rendered = "，".join(f"{key}={value}" for key, value in row.items())
        answer = f"第 {rank} 名是：{rendered}。"
    follow_up = deepcopy(previous.response)
    follow_up["answer"] = answer
    follow_up["explanation"]["route"] = "多轮上下文 → 复用上一轮排名结果"
    follow_up["explanation"]["context"] = {"previous_question": previous.question, "requested_rank": rank}
    follow_up["explanation"]["rows"] = [row]
    # Keep the full bounded query result for later ordinal questions while the
    # visible answer still contains only the requested row.
    follow_up["explanation"]["ranking_rows"] = deepcopy(rows)
    follow_up["explanation"]["ranking_question"] = explanation.get("ranking_question", previous.question)
    return follow_up


def scope_follow_up(question: str, previous: ConversationTurn | None) -> dict | None:
    """Rewrite a tightly-scoped region or country follow-up."""
    region_match = REGION_FOLLOW_UP.fullmatch(question.strip())
    country_match = COUNTRY_FOLLOW_UP.fullmatch(question.strip())
    if not region_match and not country_match:
        return None
    if not previous:
        return {"error": "这是一句范围追问，但当前没有可复用的上一轮问题。请先问一个完整的销售额或客户数量问题。"}
    explanation = previous.response.get("explanation", {})
    intent = explanation.get("intent")
    if country_match:
        if intent not in {"country_revenue", "country_customer_count"}:
            return {"error": "上一轮不是可替换国家的销售额或客户数量问题。"}
        country = country_match.group(1)
        metric = "销售额是多少？" if intent == "country_revenue" else "客户数量是多少？"
        rewritten = f"{country}{metric}"
        return {
            "question": rewritten,
            "context": {
                "previous_question": previous.question,
                "resolved_question": rewritten,
                "reused": ["metric", "dataset_scope"],
                "replaced": {"country": country},
            },
        }
    if intent != "net_sales":
        return {"error": "上一轮不是可替换区域的销售额问题，请先问例如“华东区 2024 年销售额是多少？”。"}
    year = str(explanation.get("params", {}).get("year", ""))
    if not year:
        return {"error": "上一轮没有明确年份，不能安全复用条件。"}
    region = region_match.group(1)
    hybrid = previous.response.get("mode") == "hybrid"
    rewritten = f"{region}区 {year} 年销售额是多少？"
    if hybrid:
        rewritten = rewritten[:-1] + "，同时统计口径是什么？"
    return {
        "question": rewritten,
        "context": {
            "previous_question": previous.question,
            "resolved_question": rewritten,
            "reused": ["year", "metric", *( ["document_requirement"] if hybrid else [])],
            "replaced": {"region": region},
        },
    }


def evidence_follow_up(question: str, previous: ConversationTurn | None) -> dict | None:
    """Resolve short evidence/definition questions against the last data answer."""
    normalized = re.sub(r"[\s？?。！!]", "", question)
    if not re.fullmatch(r"(?:这个|该|上个|刚才)?(?:结果|答案)?(?:的)?(?:依据|口径|定义)(?:是什么|呢|在哪里|怎么来的)?", normalized):
        return None
    if not previous:
        return {"error": "这是一句依据追问，但当前没有上一轮数据结果。请先提出一个问数问题。"}
    if previous.response.get("mode") not in {"data", "hybrid"}:
        return {"error": "上一轮不是结构化数据结果，无法安全复用为依据追问。"}
    return {"previous_question": previous.question, "previous_response": deepcopy(previous.response)}


_DEFAULT_CONVERSATION_PATH = Path(os.getenv("DATAPILOT_CONVERSATION_PATH", Path(__file__).resolve().parent.parent / "data" / "user" / "conversations.json"))
def _save_interval_from_env() -> float:
    try:
        return max(0.0, float(os.getenv("CONVERSATION_SAVE_INTERVAL_SECONDS", "1.0")))
    except ValueError:
        return 1.0


# 生产实例开启合并写：会话文件越大，"每轮整份重写"越慢（678KB 时 16.5ms/请求）。
conversations = ConversationStore(path=_DEFAULT_CONVERSATION_PATH,
                                  save_interval_seconds=_save_interval_from_env())
