"""Auditable lexical risk signals, not certification or entailment decisions.

Never joins a quantity from one page with a qualifying heading on another.
Patterns are domain-neutral: no NIST material identifiers or numeric answers.
"""
import re

PATTERNS = {
    'not_certified': r'非认证|未经认证|不属于认证|未认证|\b(?:not certified|non[- ]certified|uncertified)\b',
    'reference_value': r'参考值|参考质量分数|\breference (?:value|mass fraction)\b',
    'dispersion': r'标准差|方差|\bstandard deviation\b|\bvariance\b',
    'uncertainty': r'不确定度|覆盖区间|置信区间|\buncertainty\b|\bcoverage interval\b',
    'certified_context': r'认证值|认证质量分数|\bcertified (?:value|mass fraction)\b',
    'revision': r'修订|已废止|已作废|\brevision\b|\bsuperseded\b|\bwithdrawn\b',
}


def assess(text: str) -> dict:
    spans = []
    for role, pattern in PATTERNS.items():
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            # Don't interpret the positive substring inside an explicit denial.
            prefix = text[max(0, match.start() - 8):match.start()].lower()
            if role == 'certified_context' and re.search(r'(?:not\s+|non[- ]|非|未|不属于)$', prefix):
                continue
            spans.append({'role': role, 'text': match.group(), 'start': match.start(), 'end': match.end()})
    roles = sorted({span['role'] for span in spans})
    warnings = []
    if 'not_certified' in roles or 'reference_value' in roles:
        warnings.append('原文出现非认证或参考值语境，不可仅凭数字命中认定为认证值。')
    if 'dispersion' in roles or 'uncertainty' in roles:
        warnings.append('原文包含离散度或不确定度，不能自动将其解释为测量值或含量。')
    if 'revision' in roles:
        warnings.append('原文出现版本或修订语境；当前片段不足以确认最新有效版本。')
    return {'roles': roles, 'signals': sorted(spans, key=lambda s: (s['start'], s['role'])),
            'warnings': warnings, 'status': 'lexical_risk_signals_only',
            'scope': '当前原文片段；未绑定具体数值、表格行或跨页资格；不是事实判定。'}
