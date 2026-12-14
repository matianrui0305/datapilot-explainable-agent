"""Optional bounded semantic follow-up rewriting, never SQL execution.

The rule-based rank/scope/evidence paths run first. This adapter only handles
unresolved explicit references, and rejects invented row references.
"""
import re
import json
from .deepseek_client import complete_json, DeepSeekError


def has_reference(question: str) -> bool:
    return bool(re.search(r'这些|那些|它们|他们|她们|其中|前者|后者|刚才|上面|上一轮', question))


def resolve(question: str, previous) -> dict | None:
    if not previous or not has_reference(question):
        return None
    explanation = previous.response.get('explanation', {})
    rows = explanation.get('ranking_rows', explanation.get('rows', []))[:20]
    if not rows:
        return {'action': 'clarify', 'clarification_question': '你指的是哪些对象？请补充名称或范围。'}
    payload = {'follow_up': question, 'previous_question': explanation.get('ranking_question', previous.question),
               'previous_intent': explanation.get('intent'), 'previous_params': explanation.get('params', {}),
               'previous_rows': [{'row_id': index, 'values': row} for index, row in enumerate(rows)],
               'limits': 'Only the displayed bounded rows are available; do not infer unreturned entities.'}
    try:
        if len(json.dumps(payload, ensure_ascii=False)) > 16000:
            raise DeepSeekError('上下文证据过长，请明确要查询的对象。')
    except (TypeError, ValueError) as exc:
        raise DeepSeekError('上下文包含不能安全传递的数值类型。') from exc
    result = complete_json(
        '你是短期对话指代解析器，不生成SQL、不执行操作、不回答问题。只能根据当前问题和上一轮有界结果消解指代。'
        '保留用户本轮明确要求的指标、时间和条件；不能猜测未提供的对象、范围或业务偏好。'
        '引用对象必须来自previous_rows，以row_ids返回其零起始编号。若无法唯一消解，action=clarify。'
        '输出JSON：{"action":"rewrite|clarify","resolved_question":"独立完整问题",'
        '"row_ids":[0],"clarification_question":"必要时的简短问题"}。'
        'rewrite时必须引用至少一个已提供行，完整问题应明确写出所引用行的文本名称，不能仅说他们或这些。',
        payload, max_tokens=500)
    if result.get('action') == 'clarify':
        prompt = result.get('clarification_question')
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 300:
            raise DeepSeekError('上下文澄清响应无效。')
        return {'action': 'clarify', 'clarification_question': prompt}
    resolved, indexes = result.get('resolved_question'), result.get('row_ids')
    if result.get('action') != 'rewrite' or not isinstance(resolved, str) or not 2 <= len(resolved) <= 1000:
        raise DeepSeekError('上下文改写响应无效。')
    if not isinstance(indexes, list) or not indexes or len(indexes) > 20 or any(type(i) is not int or not 0 <= i < len(rows) for i in indexes):
        raise DeepSeekError('上下文改写引用了不可用的结果行。')
    referenced = [rows[i] for i in sorted(set(indexes))]
    for row in referenced:
        names = [value.strip() for value in row.values() if isinstance(value, str) and value.strip() and not re.fullmatch(r'[\d.\-]+', value)]
        if not names or not any(name in resolved for name in names):
            raise DeepSeekError('上下文改写未明确保留所引用对象的名称。')
    return {'action': 'rewrite', 'question': resolved.strip(), 'context': {
        'method': 'bounded_model_reference_resolution', 'previous_question': payload['previous_question'],
        'original_follow_up': question, 'resolved_question': resolved.strip(),
        'referenced_rows': referenced, 'row_ids': sorted(set(indexes)),
        'limitations': 'Only previous bounded result; rewrite validity is not query-answer correctness.'}}
