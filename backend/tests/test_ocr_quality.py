from pathlib import Path
import pytest

from ocr_quality import generate_report, similarity


def test_similarity_has_clear_boundaries():
    assert similarity("same text", "same text") == 1.0
    assert similarity("abc", "xyz") == 0.0


@pytest.mark.skipif(not (Path(__file__).resolve().parents[1] / "data/ohr_bench/sample.json").exists(), reason="Optional OHR-Bench fixture not installed")
def test_ohr_quality_report_is_traceable():
    report = generate_report()
    assert report["dataset"] == "opendatalab/OHR-Bench"
    assert len(report["pages"]) == 8
    assert 0 < report["mean_character_similarity"] <= 1
    assert "not the official" in report["method"]
