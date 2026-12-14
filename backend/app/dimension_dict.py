"""从官方 Chinook 数据库生成艺术家/专辑维度词典。

约束（沿用组长交接文档的原则）：实体值必须真实存在于数据库，不允许模型虚构。
"""
from __future__ import annotations

import sqlite3
import threading

_LOCK = threading.Lock()
_CACHE: dict[str, dict[str, str]] = {}


def _squash(text: str) -> str:
    """去掉所有空白并转小写，用于跨空格/空白的实体匹配。"""
    return "".join(text.split()).lower()


def _load(kind: str) -> dict[str, str]:
    """kind in {'artist','album'} → {小写规范名: 数据库原值}"""
    with _LOCK:
        if kind in _CACHE:
            return _CACHE[kind]
        mapping: dict[str, str] = {}
        try:
            from .chinook import DB
            if DB.exists():
                with sqlite3.connect(DB) as connection:
                    if kind == "artist":
                        rows = connection.execute('SELECT Name FROM Artist').fetchall()
                    else:
                        rows = connection.execute('SELECT DISTINCT Title FROM Album').fetchall()
                    for row in rows:
                        name = row[0]
                        if isinstance(name, str) and len(name.strip()) >= 3:
                            mapping[name.strip().lower()] = name.strip()
        except Exception:  # noqa: BLE001 - 词典不可用时退化为"不做实体匹配"
            mapping = {}
        _CACHE[kind] = mapping
        return mapping


def match(kind: str, question: str) -> str | None:
    """在问题里找最长的、数据库中真实存在的实体名（不区分大小写）。

    同时比较"原样"和"去掉所有空白"两种形态：
    question_scope.supported() 会先剥掉空格再调解析器，所以
    「Iron Maiden的销售额」传进来时可能已经是「IronMaiden的销售额」。
    """
    mapping = _load(kind)
    if not mapping:
        return None
    plain = question.lower()
    compact = _squash(question)
    best_key: str | None = None
    for key in mapping:
        hit = key in plain or _squash(key) in compact
        if hit and (best_key is None or len(key) > len(best_key)):
            best_key = key
    return mapping[best_key] if best_key else None


def artists() -> dict[str, str]:
    return _load("artist")


def albums() -> dict[str, str]:
    return _load("album")


def reset_cache() -> None:
    with _LOCK:
        _CACHE.clear()
