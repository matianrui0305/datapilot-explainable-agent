"""Actual CPU OCR on generated, explicitly synthetic Chinese fixtures.

Not an independent scan benchmark. Keeps images, expected text, recognition,
character error rate and numeric checks for manual review; no online calls.
"""
import io
import json
import platform
import time
from datetime import datetime, timezone
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from app.ocr import image as recognize


def edit_distance(a, b):
    previous = list(range(len(b) + 1))
    for i, first in enumerate(a, 1):
        current = [i]
        for j, second in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (first != second)))
        previous = current
    return previous[-1]


def compact(text):
    return ''.join(text.split())


def main():
    root = Path(__file__).resolve().parent.parent
    output = root / 'outputs/ocr-smoke'
    output.mkdir(parents=True, exist_ok=True)
    font_path = Path(r'C:\Windows\Fonts\simhei.ttf')
    if not font_path.is_file():
        raise SystemExit('This Windows fixture needs simhei.ttf; supply an equivalent Chinese font before running.')
    font = ImageFont.truetype(str(font_path), 40)
    lines = ['经营指标核对', '客户国家：加拿大', '订单金额：200000', '退款金额：15000', '净销售额：185000']
    expected = '\n'.join(lines)
    canvas = Image.new('RGB', (1000, 430), 'white')
    draw = ImageDraw.Draw(canvas)
    for i, line in enumerate(lines):
        draw.text((45, 35 + i * 75), line, font=font, fill='black')
    variants = [('upright', canvas), ('rotated_90', canvas.rotate(90, expand=True)),
                ('low_contrast', canvas.convert('L').point(lambda value: 170 + value // 4).convert('RGB'))]
    results = []
    for name, picture in variants:
        path = output / f'{name}.png'
        picture.save(path)
        buffer = io.BytesIO()
        picture.save(buffer, format='PNG')
        started = time.perf_counter()
        actual, regions = recognize(buffer.getvalue())
        expected_compact, actual_compact = compact(expected), compact(actual)
        numeric = {value: value in actual_compact for value in ('200000', '15000', '185000')}
        results.append({'fixture': name, 'expected': expected, 'recognized': actual,
                        'character_error_rate': round(edit_distance(expected_compact, actual_compact) / len(expected_compact), 4),
                        'numeric_checks': numeric, 'all_numbers_preserved': all(numeric.values()),
                        'latency_ms': round((time.perf_counter() - started) * 1000, 2), 'regions': regions})
        print(name, results[-1]['character_error_rate'], results[-1]['all_numbers_preserved'], flush=True)
    report = {'generated_at': datetime.now(timezone.utc).isoformat(), 'hardware': platform.platform(),
              'scope': 'Three generated Chinese images; actual RapidOCR CPU inference, not real-world OCR accuracy.',
              'results': results}
    (root / 'outputs/ocr-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
