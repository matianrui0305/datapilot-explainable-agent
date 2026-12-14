"""Safe, dependency-light document ingestion boundary for the RAG index."""

from __future__ import annotations

import hashlib
import io
import json
import re
import logging
import os
import uuid
from html.parser import HTMLParser
from pathlib import Path

from pypdf import PdfReader
from .document_quality import assess
from .outline import extract_outline
from .ocr import image as ocr_image, pdf_page as ocr_pdf_page, OcrUnavailable
from .table_layout import detect as detect_tables
from .chart_layout import detect as detect_charts


UPLOAD_DIR = Path(os.getenv(
    "DATAPILOT_UPLOAD_DIR",
    str(Path(__file__).resolve().parent.parent / "data" / "uploads"),
))
MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 100
TEXT_FORMATS = {".txt", ".md", ".csv", ".json", ".html"}
IMAGE_FORMATS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
ALLOWED = TEXT_FORMATS | IMAGE_FORMATS | {".pdf"}


class DocumentImportError(ValueError):
    pass


class _VisibleHtml(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.hidden_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden_depth += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.hidden_depth:
            self.hidden_depth -= 1

    def handle_data(self, data):
        if not self.hidden_depth and data.strip():
            self.parts.append(data.strip())


def _decode_text(extension: str, content: bytes) -> str:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DocumentImportError("文本文件必须使用 UTF-8 编码。") from exc
    if extension == ".json":
        try:
            return json.dumps(json.loads(text), ensure_ascii=False, indent=2)
        except json.JSONDecodeError as exc:
            raise DocumentImportError("JSON 文件格式无效。") from exc
    if extension == ".html":
        parser = _VisibleHtml()
        parser.feed(text)
        return "\n".join(parser.parts)
    return text


def _safe_name(filename: str) -> str:
    name = Path(filename).name.strip()
    if not name or name in {".", ".."}:
        raise DocumentImportError("文件名无效。")
    return re.sub(r"[^\w.\-\u4e00-\u9fff]", "_", name)[:120]


def extract(filename: str, content: bytes) -> dict:
    name = _safe_name(filename)
    extension = Path(name).suffix.lower()
    if extension not in ALLOWED:
        raise DocumentImportError("不支持该文件类型；仅支持文本、PDF及常见图片格式。")
    if not content:
        raise DocumentImportError("文件内容为空。")
    if len(content) > MAX_BYTES:
        raise DocumentImportError("文件超过 10 MB 的演示版限制。")
    extraction = {"method": "text", "ocr_pages": 0, "regions": 0, "table_candidates": 0, "chart_candidates": 0}
    if extension in TEXT_FORMATS:
        text = _decode_text(extension, content)
        pages = [{"page": 1, "text": text.strip()}]
    elif extension in IMAGE_FORMATS:
        try:
            text, regions = ocr_image(content)
        except (OcrUnavailable, ValueError) as exc:
            raise DocumentImportError(str(exc)) from exc
        if not text:
            raise DocumentImportError("图片中没有识别到文字。")
        tables = detect_tables(regions)
        charts = detect_charts(regions)
        pages = [{"page": 1, "text": text, "ocr": True, "regions": regions, "tables": tables, "charts": charts}]
        extraction = {"method": "ocr", "ocr_pages": 1, "regions": len(regions), "table_candidates": len(tables), "chart_candidates": len(charts)}
    else:
        try:
            reader = PdfReader(io.BytesIO(content))
            if reader.is_encrypted:
                raise DocumentImportError("暂不支持加密 PDF。")
            if len(reader.pages) > MAX_PAGES:
                raise DocumentImportError("PDF 超过 100 页的演示版限制。")
            pages = []
            for index, page in enumerate(reader.pages):
                text = (page.extract_text() or "").strip()
                if text:
                    pages.append({"page": index + 1, "text": text, "ocr": False, "regions": []})
                    continue
                try:
                    ocr_text, regions = ocr_pdf_page(content, index)
                except (OcrUnavailable, ValueError) as exc:
                    raise DocumentImportError(str(exc)) from exc
                tables = detect_tables(regions)
                charts = detect_charts(regions)
                pages.append({"page": index + 1, "text": ocr_text, "ocr": True, "regions": regions, "tables": tables, "charts": charts})
                extraction["ocr_pages"] += 1
                extraction["regions"] += len(regions)
                extraction["table_candidates"] += len(tables)
                extraction["chart_candidates"] += len(charts)
            extraction["method"] = "hybrid_text_ocr" if extraction["ocr_pages"] else "pdf_text"
        except DocumentImportError:
            raise
        except Exception as exc:
            raise DocumentImportError("PDF 无法解析或文件已损坏。") from exc
        if not any(page["text"] for page in pages):
            raise DocumentImportError("该 PDF 没有可提取或可识别的文字。")
    quality, complexity = assess(pages)
    outline = extract_outline(pages)
    return {
        "id": hashlib.sha256(content).hexdigest()[:16],
        "filename": name,
        "sha256": hashlib.sha256(content).hexdigest(),
        "bytes": len(content),
        "format": extension.lstrip("."),
        "pages": pages,
        "quality": quality,
        "complexity": complexity,
        "outline": outline,
        "extraction": extraction,
    }


def persist(document: dict, original_content: bytes | None = None) -> Path:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    target = UPLOAD_DIR / f"{document['id']}.json"
    if original_content is not None:
        if len(original_content) > MAX_BYTES or hashlib.sha256(original_content).hexdigest() != document['sha256']:
            raise DocumentImportError('原文件与索引哈希不一致，未保存。')
        original = UPLOAD_DIR / f"{document['id']}.source"
        original_temp = original.with_suffix('.' + uuid.uuid4().hex + '.tmp')
        try:
            original_temp.write_bytes(original_content)
            original_temp.replace(original)
        finally:
            original_temp.unlink(missing_ok=True)
    temporary = target.with_suffix('.' + uuid.uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    try:
        from .semantic_contract import invalidate
        invalidate()
    except ImportError:
        pass
    return target


def read_document(document_id: str) -> dict:
    if not re.fullmatch(r'[0-9a-f]{16}', document_id):
        raise DocumentImportError('文档编号格式无效。')
    document = load_persisted(UPLOAD_DIR / f'{document_id}.json')
    if document is None or document['id'] != document_id:
        raise DocumentImportError('文档不存在或索引损坏，请重新上传。')
    return document


def original_content(document_id: str) -> tuple[dict, bytes]:
    document = read_document(document_id)
    path = UPLOAD_DIR / f'{document_id}.source'
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise DocumentImportError('原文件未保存或大小异常；历史上传需要重新导入。')
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != document['sha256']:
        raise DocumentImportError('原文件哈希与索引不一致，不提供未验证文件。')
    return document, content


def load_persisted(path: Path) -> dict | None:
    """One damaged upload must not make all healthy documents unavailable."""
    try:
        item = json.loads(path.read_text(encoding='utf-8'))
        required = ('id', 'filename', 'sha256', 'bytes', 'format', 'pages')
        if not isinstance(item, dict) or any(key not in item for key in required):
            raise ValueError('missing document metadata')
        if not isinstance(item['pages'], list) or any(not isinstance(p, dict) or not isinstance(p.get('text'), str) for p in item['pages']):
            raise ValueError('invalid document pages')
        return item
    except (OSError, ValueError, UnicodeError):
        logging.getLogger(__name__).warning('Skipping damaged upload index: %s', path.name)
        return None


def list_documents() -> list[dict]:
    if not UPLOAD_DIR.exists():
        return []
    documents = []
    for path in sorted(UPLOAD_DIR.glob("*.json")):
        item = load_persisted(path)
        if item is None:
            documents.append({'id': path.stem, 'filename': path.name, 'status': 'damaged_index', 'quality': {'status': 'warning', 'warnings': ['索引损坏，未删除原文件，请重新导入原文。']}})
            continue
        summary = {key: item[key] for key in ("id", "filename", "sha256", "bytes", "format")}
        summary["quality"] = item.get("quality")
        summary["complexity"] = item.get("complexity")
        summary["outline"] = item.get("outline")
        summary["semantic_contract_enabled"] = item.get("semantic_contract_enabled", False)
        summary['page_count'] = len(item['pages'])
        summary['original_available'] = (UPLOAD_DIR / f"{item['id']}.source").is_file()
        documents.append(summary)
    return documents
