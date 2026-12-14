"""Explainable outline extraction for regular and mildly irregular documents."""

from __future__ import annotations

import re


_NUMBERED = re.compile(r"^\s*(?P<number>\d+(?:[.．]\d+){0,5})[、.．]?\s*(?P<title>.+?)\s*$")
_CHINESE = re.compile(r"^\s*第(?P<number>[一二三四五六七八九十百]+)[章节篇部]\s*(?P<title>.+?)\s*$")
_MARKDOWN = re.compile(r"^\s*(?P<marks>#{1,6})\s+(?P<title>.+?)\s*$")
_TOC_PAGE = re.compile(r"^(?P<title>.+?)(?:\s*[.．·…_—-]{2,}\s*|\s{2,})(?P<page>\d{1,4})\s*$")


def _clean_title(title: str) -> str:
    return re.sub(r"\s+", " ", title).strip(" .．·…_—-\t")


def _number_level(number: str) -> int:
    return min(number.replace("．", ".").count(".") + 1, 6)


def extract_outline(pages: list[dict]) -> dict:
    """Return a conservative, auditable hierarchy without pretending to use OCR/LLMs."""
    entries: list[dict] = []
    seen: set[tuple[str, int | None]] = set()
    irregular_signals: list[str] = []

    for source_page in pages:
        physical_page = source_page.get("page")
        for raw_line in source_page.get("text", "").splitlines():
            line = raw_line.strip()
            if not line or len(line) > 140:
                continue
            title = ""
            level = 1
            printed_page = None
            method = ""

            match = _MARKDOWN.match(line)
            if match:
                title = match.group("title")
                level = len(match.group("marks"))
                method = "markdown_heading"
            else:
                toc_match = _TOC_PAGE.match(line)
                candidate = toc_match.group("title") if toc_match else line
                printed_page = int(toc_match.group("page")) if toc_match else None
                match = _NUMBERED.match(candidate)
                if match:
                    title = match.group("title")
                    level = _number_level(match.group("number"))
                    method = "numbered_heading"
                else:
                    match = _CHINESE.match(candidate)
                    if match:
                        title = match.group("title")
                        method = "chinese_heading"
                    elif toc_match:
                        title = candidate
                        method = "toc_page_alignment"
                        irregular_signals.append("目录项未使用标准编号或点线，已通过末尾页码识别")

            title = _clean_title(title)
            if not title or len(title) < 2 or len(title) > 100:
                continue
            identity = (title, printed_page)
            if identity in seen:
                continue
            seen.add(identity)
            entries.append({
                "title": title,
                "level": level,
                "source_page": physical_page,
                "printed_page": printed_page,
                "method": method,
            })

    levels = sorted({entry["level"] for entry in entries})
    if entries and levels and levels[0] > 1:
        irregular_signals.append("目录层级从二级或更深层级开始")
    return {
        "status": "detected" if entries else "not_detected",
        "entries": entries,
        "entry_count": len(entries),
        "max_level": max(levels, default=0),
        "irregular": bool(irregular_signals),
        "warnings": list(dict.fromkeys(irregular_signals)),
        "method": "rule-based heading and trailing-page-number recognition",
    }
