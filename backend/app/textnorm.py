"""文本归一化：全角数字、中文数字年份。

动机（对抗测试发现）：用户写「２０２２年」或「二零二二年」时，
正则只认半角阿拉伯数字，年份被静默丢弃，于是答成"全部历史"——这是静默错答。
"""
from __future__ import annotations

import re

_FULLWIDTH = str.maketrans("０１２３４５６７８９", "0123456789")
_CN_DIGITS = {
    "零": "0", "〇": "0", "○": "0",
    "一": "1", "二": "2", "三": "3", "四": "4", "五": "5",
    "六": "6", "七": "7", "八": "8", "九": "9",
}
_CN_YEAR = re.compile(r"([零〇○一二三四五六七八九]{4})\s*年")


def _cn_year(match: re.Match) -> str:
    return "".join(_CN_DIGITS.get(ch, ch) for ch in match.group(1)) + "年"


def normalize(text: str) -> str:
    """把全角数字和中文数字年份转成半角阿拉伯数字。"""
    if not isinstance(text, str):
        return text
    normalized = text.translate(_FULLWIDTH)
    return _CN_YEAR.sub(_cn_year, normalized)


def collapse_repetition(text: str, min_unit: int = 2, min_repeats: int = 3) -> str:
    """折叠整句完全重复的输入，例如同一句连写 12 次只保留一次。

    只处理严格的周期串（s == head * n），不会改动正常的长问题。
    动机：重复输入会让全匹配语法失效并落到开放式规划，误触发口径澄清。
    """
    if not isinstance(text, str):
        return text
    compact = text.strip()
    length = len(compact)
    for unit in range(min_unit, length // min_repeats + 1):
        if length % unit:
            continue
        head = compact[:unit]
        if head * (length // unit) == compact:
            return head
    return compact


# 常见的"多余修饰字"：用户手误或口语习惯会把它们贴在实体前面
# （如「未客户」「没订单」）。系统对这类输入本来就是靠实体子串容错命中，
# 这里只把**识别依据**如实记录下来，供回答里展示"原词 / 命中词 / 原因"。
_NOISE_PREFIXES = ("未", "没", "无", "非", "不")
_CORE_TERMS = (
    "客户", "订单", "发票", "曲目", "专辑", "艺术家", "音乐类型",
    "播放列表", "员工", "销售额", "销量",
)


def surface_tolerance(question: str) -> dict | None:
    """识别"实体前多了修饰字"的输入，返回一条识别依据（不改写、不影响匹配）。"""
    text = str(question or "").strip()
    if not text:
        return None
    for term in sorted(_CORE_TERMS, key=len, reverse=True):
        start = text.find(term)
        while start != -1:
            prefix = text[start - 1] if start > 0 else ""
            if prefix in _NOISE_PREFIXES:
                surface = prefix + term
                return {
                    "kind": "surface_tolerance",
                    "original": surface,
                    "matched": term,
                    "reason": f"「{surface}」中的「{prefix}」按修饰噪声忽略，按已知实体「{term}」理解",
                }
            start = text.find(term, start + 1)
    return None
