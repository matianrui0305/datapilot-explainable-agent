from types import SimpleNamespace
import pytest
from app import ocr


def test_oversized_pdf_never_allocates_bitmap_and_closes(monkeypatch):
    import fitz
    called = []
    page = SimpleNamespace(rect=SimpleNamespace(width=10000, height=10000),
                           get_pixmap=lambda **kw: pytest.fail('must reject before rendering'))
    document = SimpleNamespace(load_page=lambda index: page, close=lambda: called.append('closed'))
    monkeypatch.setattr(fitz, 'open', lambda **kw: document)
    with pytest.raises(ValueError):
        ocr.pdf_page(b'placeholder', 0)
    assert called == ['closed']


def test_pdf_closes_when_page_loading_fails(monkeypatch):
    import fitz
    called = []
    def fail(index):
        raise IndexError('missing page')
    monkeypatch.setattr(fitz, 'open', lambda **kw: SimpleNamespace(load_page=fail, close=lambda: called.append('closed')))
    with pytest.raises(ValueError):
        ocr.pdf_page(b'placeholder', 9)
    assert called == ['closed']


def test_confident_sideways_crops_still_trigger_page_recovery():
    regions = [{'text': '订单金额200000', 'confidence': 0.999,
                'box': [[10, 10], [25, 10], [25, 180], [10, 180]]},
               {'text': '退款金额15000', 'confidence': 0.999,
                'box': [[50, 10], [65, 10], [65, 180], [50, 180]]}]
    assert ocr._quality('经营指标金额核对' * 10, regions) < 0.72
