"""Download a small, reproducible OHR-Bench sample through the HF dataset API.

The full official PDF archive is about 1.5 GB.  V0.3 keeps only representative
ground-truth/OCR text rows, while retaining the exact upstream revision and row
offsets so that the sample can be audited and regenerated.
"""

from __future__ import annotations

import json
import os
import ssl
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


DATASET = "opendatalab/OHR-Bench"
REVISION = "7f833e3eda9a571a9ea545a8f6d476fa1685033d"
OFFSETS = (0, 1200, 2400, 3600, 4800, 6000, 7200, 8400)
OUTPUT = Path(__file__).resolve().parent / "data" / "ohr_bench" / "sample.json"


def opener() -> urllib.request.OpenerDirector:
    proxy = os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY")
    handlers: list[urllib.request.BaseHandler] = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    return urllib.request.build_opener(*handlers)


def fetch_row(client: urllib.request.OpenerDirector, offset: int) -> dict:
    query = urllib.parse.urlencode(
        {"dataset": DATASET, "config": "default", "split": "train", "offset": offset, "length": 1}
    )
    url = f"https://datasets-server.huggingface.co/rows?{query}"
    with client.open(url, timeout=90) as response:
        row = json.loads(response.read())["rows"][0]["row"]
    return {
        "offset": offset,
        "domain": row["domain"],
        "doc_name": row["doc_name"],
        "page_idx": row["page_idx"],
        "gt_text": row["gt_text"],
        "ocr_text": row["semantic_noise_MinerU_moderate"],
        "ocr_variant": "semantic_noise_MinerU_moderate",
    }


def main() -> None:
    rows = [fetch_row(opener(), offset) for offset in OFFSETS]
    payload = {
        "dataset": DATASET,
        "dataset_url": "https://huggingface.co/datasets/opendatalab/OHR-Bench",
        "revision": REVISION,
        "license": "CC-BY-4.0",
        "usage": "research demo; see upstream copyright statement",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "selection": {"method": "fixed row offsets", "offsets": list(OFFSETS)},
        "rows": rows,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"saved {len(rows)} official rows to {OUTPUT}")


if __name__ == "__main__":
    main()
