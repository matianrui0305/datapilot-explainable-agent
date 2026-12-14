"""Conservative text-section boundaries; table rows are not headings."""
import re

_MARKDOWN = re.compile(r"^\s*(#{1,6})\s+(.{2,100})$")
_NUMBER = re.compile(r"^\s*(\d+(?:[.．]\d+){0,5})[、.．]?\s+([A-Za-z\u4e00-\u9fff].{1,98})$")
_CHINESE = re.compile(r"^\s*第[一二三四五六七八九十百\d]+[章节篇部]\s*(.{2,100})$")


def heading(line: str):
    match = _MARKDOWN.fullmatch(line)
    if match:
        return len(match[1]), match[2].strip()
    match = _NUMBER.fullmatch(line)
    if match and not re.search(r"[。！？!?；;]", match[2]):
        return match[1].replace("．", ".").count(".") + 1, match[2].strip()
    match = _CHINESE.fullmatch(line)
    if match:
        return 1, match[1].strip()
    return None


def sections(text: str) -> list[dict]:
    blocks, path, lines = [], [], []

    def flush():
        content = "\n".join(lines).strip()
        if content:
            blocks.append({"text": content, "section_path": [title for _, title in path]})

    for line in text.splitlines():
        found = heading(line)
        if found:
            flush()
            lines = []
            level, title = found
            path = [(depth, name) for depth, name in path if depth < level]
            path.append((level, title))
        else:
            lines.append(line)
    flush()
    return blocks or [{"text": text, "section_path": []}]
