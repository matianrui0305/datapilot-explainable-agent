"""Auditable typo correction and business-term normalization."""

REPLACEMENTS = (
    ("销受额", "销售额", "常见错别字"),
    ("销售颚", "销售额", "常见错别字"),
    ("华冻", "华东", "区域错别字"),
    ("华难", "华南", "区域错别字"),
    ("华倍", "华北", "区域错别字"),
    ("营业额", "销售额", "业务同义词"),
    ("营收", "销售额", "业务同义词"),
)


def normalize(question: str) -> tuple[str, list[dict]]:
    normalized = question
    corrections = []
    for original, replacement, reason in REPLACEMENTS:
        if original in normalized:
            normalized = normalized.replace(original, replacement)
            corrections.append({"original": original, "replacement": replacement, "reason": reason})
    return normalized, corrections
