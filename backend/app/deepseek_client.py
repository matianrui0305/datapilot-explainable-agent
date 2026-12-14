"""Optional DeepSeek grounded-generation adapter.

The model receives only bounded retrieved evidence. A missing key or provider
failure never prevents the deterministic DataPilot fallback from answering.
"""

from __future__ import annotations

import contextvars
import json
import os
import re

import httpx
from dotenv import load_dotenv


load_dotenv()


class DeepSeekError(RuntimeError):
    pass


_DEADLINE = contextvars.ContextVar("datapilot_deepseek_deadline", default=0.0)


def set_budget(seconds: float) -> None:
    """给本次请求的整条开放路径设一个总截止时间（秒）。

    不设预算时，重试层叠加最坏可以到 30s×2（瞬时重试）×2（JSON 修复）×2（语义修复）。
    设了预算后，任何一层在预算耗尽前都会直接放弃，把最坏耗时钉死。
    """
    import time as _time
    _DEADLINE.set(_time.perf_counter() + max(1.0, float(seconds)))


def _budget_left() -> float:
    import time as _time
    deadline = _DEADLINE.get()
    if not deadline:
        return float('inf')
    return deadline - _time.perf_counter()


def _parse_json_object(content: str) -> dict:
    """Accept a JSON object with optional Markdown fencing/provider preface."""
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned[3:]
        if cleaned.rstrip().endswith("```"):
            cleaned = cleaned.rstrip()[:-3].rstrip()
    try:
        result = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start < 0 or end <= start:
            raise DeepSeekError("DeepSeek 未返回可识别的 JSON 对象。")
        candidate = cleaned[start:end + 1]
        try:
            result = json.loads(candidate)
        except json.JSONDecodeError:
            repaired = candidate.translate(str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"}))
            repaired = re.sub(r",\s*([}\]])", r"\1", repaired)
            try:
                result = json.loads(repaired)
            except json.JSONDecodeError as exc:
                raise DeepSeekError("DeepSeek 返回的 JSON 对象格式无效。") from exc
    if not isinstance(result, dict):
        raise DeepSeekError("DeepSeek 未返回 JSON 对象。")
    return result


def complete_json(system: str, user_payload: dict, *, max_tokens: int = 1200) -> dict:
    """Call DeepSeek for a bounded JSON task and reject non-object output."""
    config = settings()
    api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not config["ready"]:
        raise DeepSeekError("DeepSeek 未启用或尚未配置 API Key。")
    payload = {
        "model": config["model"],
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.0,
        "max_tokens": max_tokens,
        "stream": False,
    }
    # JSON planning and ontology selection are bounded protocol tasks.  The
    # provider currently enables thinking by default, which can consume the
    # complete output budget before a JSON body is emitted.  Keep it
    # configurable for experiments, but prefer stable non-thinking output.
    if os.getenv("DEEPSEEK_THINKING", "disabled").strip().lower() == "disabled":
        payload["thinking"] = {"type": "disabled"}
    def request(messages: list[dict]) -> str:
        transient = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout,
                     httpx.RemoteProtocolError)
        for attempt in range(2):
            if _budget_left() <= 1.0:
                raise DeepSeekError('开放式问数超出时间预算，请改用规则支持的问法或稍后重试。')
            try:
                response = httpx.post(
                    f"{config['base_url']}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={**payload, "messages": messages},
                    timeout=config["timeout_seconds"],
                )
                response.raise_for_status()
                return response.json()["choices"][0]["message"]["content"]
            except transient:
                if attempt:
                    raise
        raise DeepSeekError("DeepSeek 瞬时连接重试失败。")

    try:
        content = request(payload["messages"])
        try:
            result = _parse_json_object(content)
        except DeepSeekError as first_error:
            repair_messages = [
                {"role": "system", "content": "你是 JSON 格式修复器。保持原对象语义，只返回一个严格合法的 JSON 对象，不要解释。"},
                {"role": "user", "content": content[:12000]},
            ]
            if _budget_left() <= 5.0:
                raise DeepSeekError('开放式问数超出时间预算，未执行格式修复重试。')
            try:
                result = _parse_json_object(request(repair_messages))
            except DeepSeekError as retry_error:
                raise DeepSeekError(f"DeepSeek JSON 格式修复重试失败：{retry_error}") from first_error
    except DeepSeekError:
        raise
    except (httpx.HTTPError, KeyError, IndexError, TypeError) as exc:
        raise DeepSeekError(f"DeepSeek 调用失败：{type(exc).__name__}") from exc
    return result


def _true(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def settings() -> dict:
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    enabled = _true(os.getenv("DEEPSEEK_ENABLED"))
    return {
        "provider": "DeepSeek",
        "enabled": enabled,
        "configured": bool(key),
        "ready": enabled and bool(key),
        "base_url": os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/"),
        "model": os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash"),
        "timeout_seconds": float(os.getenv("DEEPSEEK_TIMEOUT_SECONDS", "30")),
        "thinking": os.getenv("DEEPSEEK_THINKING", "disabled").strip().lower(),
    }


def generate_grounded_answer(question: str, sources: list[dict], structured_context: str | None = None) -> dict:
    config = settings()
    evidence = []
    if structured_context:
        evidence.append({"id": "DATA", "type": "database_result", "text": structured_context[:1500]})
    for index, source in enumerate(sources[:3], 1):
        evidence.append({
            "id": f"DOC{index}",
            "type": source.get("evidence_type", "document_fact"),
            "document": source.get("document"),
            "page": source.get("page"),
            "text": source.get("snippet", "")[:1800],
            "evidence_qualification": source.get("evidence_qualification", {}),
        })
    system = (
        "你是企业数据问答助手。只能使用给定 evidence，不能补充外部事实或猜测。"
        "若证据不足要明确说明。输出 JSON 对象，格式示例："
        '{"answer":"简洁中文答案","citations":["DOC1"],"insufficient":false}。'
        "citations 只能使用 evidence 中存在的 id。"
        "evidence_qualification 是规则风险提示，不是事实证明。不得把参考值、标准差或不确定度"
        "当成认证值或含量；不得用另一页的通用定义赋予本页数字资格。"
        "不能从词语出现推断某个数字的角色，无法绑定具体值、单位和语境时说明证据不足。"
        "文档标题与其紧随正文属于同一局部语境：若标题点明提问对象、正文直接说明其时期或阶段，"
        "应回答‘该章节把该主题置于某时期/阶段的语境’，并说明这是章节语境而非对象成熟度；"
        "不要把这种可限定表达一律判为证据不足，也不要省略限定语。"
        "同一证据中若同时出现【表格结构】和【OCR 原始文本】，【表格结构】是经坐标对齐的行列权威视图；"
        "两者行序不一致时以【表格结构】为准，不得据此判定证据冲突；回答多行或多列对应关系时必须按表格结构对齐。"
    )
    result = complete_json(system, {"question": question, "evidence": evidence}, max_tokens=700)
    answer = result.get("answer")
    citations = result.get("citations", [])
    allowed_ids = {item["id"] for item in evidence}
    if not isinstance(answer, str) or not answer.strip():
        raise DeepSeekError("DeepSeek 返回了空答案。")
    if not isinstance(citations, list) or any(not isinstance(item, str) or item not in allowed_ids for item in citations):
        raise DeepSeekError("DeepSeek 返回了无效证据编号。")
    insufficient = result.get("insufficient")
    if not isinstance(insufficient, bool):
        raise DeepSeekError("DeepSeek 返回的证据不足标记不是布尔值。")
    if not insufficient and not citations:
        raise DeepSeekError("DeepSeek 的实质性回答未提供证据编号。")
    return {
        "answer": answer.strip(),
        "citations": citations,
        "insufficient": insufficient,
        "provider": config["provider"],
        "model": config["model"],
        "evidence_ids": sorted(allowed_ids),
    }
