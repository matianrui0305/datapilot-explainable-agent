"""CPU OCR adapter with page/region evidence for images and scanned PDFs."""
from __future__ import annotations

from functools import lru_cache
import io
from statistics import median


class OcrUnavailable(RuntimeError):
    pass


def _order_regions(regions: list[dict]) -> list[dict]:
    """Order OCR blocks by visual row, then left-to-right inside each row.

    A global ``(min y, min x)`` sort splits a table row whenever its cells sit
    a few pixels apart vertically, which makes the flat OCR text disagree with
    the table structure recovered by ``table_layout``.  Clustering by row
    centre keeps cells of the same row together.
    """
    if len(regions) < 2:
        return regions
    metrics: list[dict] = []
    for item in regions:
        box = item.get("box") or []
        if len(box) < 4:
            return regions
        try:
            xs = [float(point[0]) for point in box]
            ys = [float(point[1]) for point in box]
        except (TypeError, ValueError, IndexError):
            return regions
        top, bottom = min(ys), max(ys)
        metrics.append({
            "item": item,
            "left": min(xs),
            "center_y": (top + bottom) / 2,
            "height": max(1.0, bottom - top),
        })

    typical_height = median(entry["height"] for entry in metrics)
    tolerance = max(4.0, typical_height * 0.6)
    rows: list[list[dict]] = []
    for entry in sorted(metrics, key=lambda value: (value["center_y"], value["left"])):
        target = next(
            (row for row in reversed(rows[-3:])
             if abs(median(cell["center_y"] for cell in row) - entry["center_y"]) <= tolerance),
            None,
        )
        if target is None:
            rows.append([entry])
        else:
            target.append(entry)

    # Prose pages have roughly one block per line.  A pathological merge (many
    # cells collapsed into very few rows) means the height estimate is unsafe,
    # so keep the engine's original order instead of guessing.
    if len(rows) >= 2 and len(metrics) / len(rows) > 10:
        return regions

    rows.sort(key=lambda row: median(cell["center_y"] for cell in row))
    ordered = [cell["item"] for row in rows for cell in sorted(row, key=lambda value: value["left"])]
    return ordered if len(ordered) == len(regions) else regions


@lru_cache(maxsize=1)
def _engine():
    try:
        from rapidocr_onnxruntime import RapidOCR
        return RapidOCR()
    except (ImportError, OSError) as exc:
        raise OcrUnavailable("OCR 依赖尚未安装，请执行 pip install -r requirements.txt。") from exc


def _recognize_array(array) -> tuple[str, list[dict]]:
    # Page rotation is selected below. Per-crop 180° correction would make an
    # upside-down page look highly confident while reversing paragraph order.
    result, _ = _engine()(array, use_cls=False)
    regions = []
    for item in result or []:
        box, text, score = item
        cleaned = str(text).strip()
        if cleaned:
            regions.append({"text": cleaned, "confidence": round(float(score), 4), "box": [[round(float(x), 1), round(float(y), 1)] for x, y in box]})
    regions = _order_regions(regions)
    return "\n".join(item["text"] for item in regions), regions


def _quality(text: str, regions: list[dict]) -> float:
    """Comparable OCR confidence that also discourages tiny false positives."""
    if not regions:
        return 0.0
    mean_confidence = sum(item["confidence"] for item in regions) / len(regions)
    # Recognition may auto-rotate individual crops while the page's reading
    # order remains sideways. Confidence alone misses that failure.
    elongated = []
    for region in regions:
        box = region.get('box', [])
        if len(box) >= 4 and len(region.get('text', '')) >= 4:
            xs, ys = zip(*box)
            elongated.append(max(ys) - min(ys) > 1.8 * max(1, max(xs) - min(xs)))
    orientation_factor = 0.6 if len(elongated) >= 2 and sum(elongated) / len(elongated) >= 0.6 else 1.0
    return mean_confidence * min(1.0, max(1, len(text.replace("\n", ""))) / 40) * orientation_factor


def _recognize_with_recovery(picture) -> tuple[str, list[dict]]:
    """Try one enhanced pass first; spend extra OCR passes only on weak pages."""
    import numpy as np
    from PIL import ImageOps

    candidates: list[tuple[float, int, str, list[dict]]] = []
    enhanced = ImageOps.autocontrast(ImageOps.grayscale(picture))
    text, regions = _recognize_array(np.asarray(enhanced))
    candidates.append((_quality(text, regions), 0, text, regions))
    best = candidates[0]
    # Good pages stay fast. Weak, blank or upside-down pages get orientation recovery.
    if best[0] < 0.72:
        # Preserve the unenhanced image as a fallback because autocontrast can
        # erase faint coloured text on some scans.
        text, regions = _recognize_array(np.asarray(picture))
        candidates.append((_quality(text, regions), 0, text, regions))
        for rotation in (90, 180, 270):
            rotated = enhanced.rotate(rotation, expand=True)
            text, regions = _recognize_array(np.asarray(rotated))
            candidates.append((_quality(text, regions), rotation, text, regions))
        best = max(candidates, key=lambda item: item[0])

    _, rotation, text, regions = best
    for region in regions:
        region["rotation"] = rotation
        if rotation:
            width, height = picture.size
            def original_point(point):
                x, y = point
                if rotation == 90:
                    return [round(width - y, 1), round(x, 1)]
                if rotation == 180:
                    return [round(width - x, 1), round(height - y, 1)]
                return [round(y, 1), round(height - x, 1)]
            region["box"] = [original_point(point) for point in region["box"]]
        region["coordinate_frame"] = "original_image"
    return text, regions


def image(content: bytes) -> tuple[str, list[dict]]:
    try:
        from PIL import Image
        with Image.open(io.BytesIO(content)) as source:
            if source.width * source.height > 30_000_000:
                raise ValueError("图片像素超过 3000 万限制。")
            with source.convert("RGB") as picture:
                return _recognize_with_recovery(picture)
    except OcrUnavailable:
        raise
    except Exception as exc:
        raise ValueError("图片无法解析或 OCR 失败。") from exc


def pdf_page(content: bytes, page_index: int) -> tuple[str, list[dict]]:
    document = None
    try:
        import fitz
        import numpy as np
        document = fitz.open(stream=content, filetype="pdf")
        page = document.load_page(page_index)
        # Check dimensions before allocating a rendered bitmap.
        import math
        width, height = float(page.rect.width), float(page.rect.height)
        if not all(math.isfinite(value) and value > 0 for value in (width, height)) or math.ceil(width * 2) * math.ceil(height * 2) > 30_000_000:
            raise ValueError("PDF 页面渲染像素超过 3000 万限制。")
        pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
        array = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n)
        from PIL import Image
        with Image.fromarray(array) as picture:
            return _recognize_with_recovery(picture)
    except OcrUnavailable:
        raise
    except Exception as exc:
        raise ValueError("PDF 页面渲染或 OCR 失败。") from exc
    finally:
        if document is not None:
            document.close()
