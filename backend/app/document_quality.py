"""Explainable, dependency-free document quality and complexity heuristics."""

from __future__ import annotations

import re
from math import atan2, degrees, isfinite
from statistics import median


# 常见繁体字 → 简体字。只收“繁体专用字形”，避免把简繁同形字误报。
TRADITIONAL_TO_SIMPLIFIED = {
    "銷": "销", "額": "额", "與": "与", "須": "须", "財": "财", "務": "务",
    "確": "确", "認": "认", "為": "为", "準": "准", "這": "这", "個": "个",
    "們": "们", "來": "来", "時": "时", "間": "间", "對": "对", "於": "于",
    "還": "还", "進": "进", "數": "数", "據": "据", "計": "计", "劃": "划",
    "報": "报", "導": "导", "標": "标", "總": "总", "結": "结", "產": "产",
    "業": "业", "營": "营", "運": "运", "轉": "转", "費": "费", "價": "价",
    "發": "发", "開": "开", "關": "关", "係": "系", "統": "统", "應": "应",
    "當": "当", "點": "点", "線": "线", "圖": "图", "檔": "档", "驗": "验",
    "證": "证", "風": "风", "險": "险", "審": "审", "調": "调", "變": "变",
    "動": "动", "說": "说", "實": "实", "現": "现", "過": "过", "區": "区",
    "場": "场", "長": "长", "門": "门", "問": "问", "題": "题",
    "單": "单", "質": "质", "檢": "检", "測": "测", "輸": "输",
    "銀": "银", "帳": "账", "戶": "户", "餘": "余", "萬": "万", "億": "亿",
    "會": "会", "員": "员", "級": "级", "類": "类", "讀": "读", "寫": "写",
}

# 常见业务文档错别字。命中即给建议，不自动改写原文。
COMMON_TYPOS = {
    "华冻": "华东", "帐户": "账户", "按装": "安装", "既使": "即使",
    "再接再励": "再接再厉", "迫不急待": "迫不及待", "松驰": "松弛",
    "渡假": "度假", "部份": "部分", "销售客": "销售额", "记算": "计算",
    "核箅": "核算", "增涨": "增长", "应收帐款": "应收账款", "报高": "报告",
    "数剧": "数据", "分淅": "分析", "统记": "统计", "利闰": "利润",
    "成夲": "成本", "凭怔": "凭证", "发漂": "发票", "合通": "合同",
}


def traditional_chars(text: str) -> dict:
    """Return traditional characters with counts and simplified suggestions."""
    hits: dict[str, int] = {}
    for character, simplified in TRADITIONAL_TO_SIMPLIFIED.items():
        count = text.count(character)
        if count:
            hits[f"{character}→{simplified}"] = count
    return hits


def typo_suggestions(text: str) -> dict:
    """Detect known business-document typos; suggestions only, never rewrite."""
    return {f"{wrong}→{right}": text.count(wrong)
            for wrong, right in COMMON_TYPOS.items() if text.count(wrong)}


def image_warnings(pages: list[dict]) -> list[str]:
    """Flag low-resolution / low-DPI illustrations that will look blurry."""
    low: list[str] = []
    for page in pages:
        for image in page.get("images", []) or []:
            width, height = image.get("width"), image.get("height")
            if not isinstance(width, (int, float)) or not isinstance(height, (int, float)):
                continue
            dpi = image.get("dpi") if isinstance(image.get("dpi"), (int, float)) else 96
            if dpi < 150 or min(width, height) < 200:
                low.append(f"第 {page.get('page', '?')} 页 {int(width)}×{int(height)}／{dpi} DPI")
    if not low:
        return []
    sample = "；".join(low[:3])
    return [f"检测到 {len(low)} 张插图清晰度不足（{sample}），建议改用 ≥150 DPI 或更高分辨率原图"]



def skew_signal(regions: list[dict]) -> dict:
    """Estimate horizontal text tilt from OCR quadrilaterals, not a page model."""
    angles = []
    for region in regions:
        box = region.get('box') or []
        if len(box) != 4 or len(str(region.get('text', ''))) < 4:
            continue
        try:
            points = [(float(x), float(y)) for x, y in box]
            confidence = float(region.get('confidence', 0))
        except (ValueError, TypeError):
            continue
        if not all(isfinite(value) for point in points for value in point) or not isfinite(confidence) or confidence < 0.5:
            continue
        for left, right in ((points[0], points[1]), (points[3], points[2])):
            dx, dy = right[0] - left[0], right[1] - left[1]
            if dx == dy == 0:
                continue
            angle = (degrees(atan2(dy, dx)) + 90) % 180 - 90
            if abs(angle) <= 20:
                angles.append(angle)
    if len(angles) < 6:
        return {'status':'insufficient_geometry', 'angle_degrees':None, 'samples':len(angles)}
    angle = median(angles)
    deviation = median(abs(value - angle) for value in angles)
    status = 'inconsistent_geometry' if deviation > 2 else 'tilted' if abs(angle) >= 3 else 'near_horizontal'
    return {'status':status, 'angle_degrees':round(angle, 2), 'samples':len(angles),
            'median_absolute_deviation':round(deviation, 2),
            'method':'median horizontal OCR edge angle; heuristic, no automatic pixel correction'}


def assess(pages: list[dict]) -> tuple[dict, dict]:
    texts = [page.get("text", "") for page in pages]
    content = "\n".join(texts)
    total_chars = len(content)
    empty_pages = sum(not text.strip() for text in texts)
    replacement_chars = content.count("�")
    printable_chars = sum(character.isprintable() or character.isspace() for character in content)
    printable_ratio = printable_chars / total_chars if total_chars else 0
    warnings = []
    confidence_values = [region["confidence"] for page in pages
                         for region in page.get("regions", [])
                         if isinstance(region.get("confidence"), (int, float))]
    mean_confidence = sum(confidence_values) / len(confidence_values) if confidence_values else None
    recovered_pages = [page.get("page") for page in pages
                       if any(region.get("rotation", 0) for region in page.get("regions", []))]
    if mean_confidence is not None and mean_confidence < 0.8:
        warnings.append("OCR 平均置信度偏低，关键数字和名称需核对原图")
    if recovered_pages:
        warnings.append(f"有 {len(recovered_pages)} 页经过方向恢复，建议核对识别版面")
    skew_pages = [{'page': page.get('page'), **skew_signal(page.get('regions', []))}
                  for page in pages if page.get('regions')]
    tilted = [item for item in skew_pages if item['status'] == 'tilted']
    if tilted:
        warnings.append(f"有 {len(tilted)} 页文字框显示一致倾斜（至少3度），关键表格和数字需核对原图；未自动校正")
    if empty_pages:
        warnings.append(f"有 {empty_pages} 页未提取到文字，可能包含扫描页或空白页")
    if replacement_chars:
        warnings.append(f"检测到 {replacement_chars} 个乱码替换符")
    traditional = traditional_chars(content)
    if traditional:
        detail = "、".join(f"{pair}（{count} 处）" for pair, count in list(traditional.items())[:5])
        warnings.append(
            f"检测到繁体字 {sum(traditional.values())} 处：{detail}，建议统一转换为简体后入库")
    typos = typo_suggestions(content)
    if typos:
        detail = "、".join(f"{pair}（{count} 处）" for pair, count in list(typos.items())[:5])
        warnings.append(f"检测到 {sum(typos.values())} 处疑似错别字：{detail}；仅给出校正建议，未自动改写原文")
    warnings.extend(image_warnings(pages))
    if printable_ratio < 0.98:
        warnings.append("可打印字符比例偏低，可能存在编码或解析问题")
    if total_chars < 50:
        warnings.append("有效文字过少，检索结果可能不稳定")
    quality = {
        "status": "warning" if warnings else "good",
        "warnings": warnings,
        "total_chars": total_chars,
        "empty_pages": empty_pages,
        "replacement_chars": replacement_chars,
        "traditional_chars": traditional,
        "typo_suggestions": typos,
        "printable_ratio": round(printable_ratio, 4),
        "ocr_confidence_mean": round(mean_confidence, 4) if mean_confidence is not None else None,
        "orientation_recovered_pages": recovered_pages,
        "skew_assessment": skew_pages,
    }

    heading_count = len(re.findall(r"(?m)^\s*(?:#{1,6}\s+|\d+(?:\.\d+)+\s+|[一二三四五六七八九十]+、)", content))
    table_signals = sum(line.count("|") >= 2 or line.count("\t") >= 2 for line in content.splitlines())
    formula_signals = len(re.findall(r"(?:[$].+?[$]|\bSUM\s*\(|\bAVG\s*\(|[=＋+－-]\s*\d)", content, re.IGNORECASE))
    score = 1
    score += 2 if len(pages) >= 20 else 1 if len(pages) >= 5 else 0
    score += 2 if total_chars >= 50_000 else 1 if total_chars >= 5_000 else 0
    score += 1 if heading_count >= 10 else 0
    score += 1 if table_signals or formula_signals else 0
    score = min(score, 5)
    level = "complex" if score >= 4 else "moderate" if score >= 2 else "simple"
    complexity = {
        "score": score,
        "level": level,
        "heading_count": heading_count,
        "table_signals": table_signals,
        "formula_signals": formula_signals,
        "recommended_chunk_chars": 600 if level == "complex" else 900 if level == "moderate" else 1200,
    }
    return quality, complexity
