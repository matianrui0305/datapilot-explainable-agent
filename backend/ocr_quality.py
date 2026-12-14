"""Lightweight OCR quality baseline using paired OHR-Bench sample text."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "data" / "ohr_bench" / "sample.json"
OUTPUT = ROOT.parent / "outputs" / "ocr-quality.json"


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def similarity(reference: str, candidate: str) -> float:
    return round(SequenceMatcher(None, normalize(reference), normalize(candidate), autojunk=False).ratio(), 4)


def generate_report() -> dict:
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    pages = [
        {
            "offset": row["offset"],
            "domain": row["domain"],
            "document": row["doc_name"],
            "page": row["page_idx"] + 1,
            "variant": row["ocr_variant"],
            "character_similarity": similarity(row["gt_text"], row["ocr_text"]),
        }
        for row in sample["rows"]
    ]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset": sample["dataset"],
        "revision": sample["revision"],
        "method": "difflib character sequence similarity after whitespace normalization; not the official OHR-Bench metric",
        "mean_character_similarity": round(sum(row["character_similarity"] for row in pages) / len(pages), 4),
        "pages": pages,
    }


def main() -> None:
    report = generate_report()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
