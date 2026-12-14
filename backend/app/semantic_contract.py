"""Compile trusted local business documents into auditable semantic contracts.

Contracts are deterministic declarations extracted from imported/local documents.
They define business meaning; aliases only help find a contract and never invent
one.  Every contract keeps its source hash so answers remain reproducible.
"""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache

from .rag import DOCS_DIR
from .document_formula import catalog as formula_catalog


DEFINITION = re.compile(
    r"(?P<name>[\w\u4e00-\u9fff]{2,30})(?:（(?P<aliases>[^）]{1,80})）)?"
    r"(?:定义为|是指)\s*(?P<definition>[^。\n]{2,300})[。]?"
)
TIME_BASIS = re.compile(r"统计(?:日期|时间)以(?P<value>[^。；\n]{2,80})为准")
UNIT = re.compile(r"(?:金额)?单位为(?P<value>[^。；\n]{1,40})")
DEFAULT_SCOPE = re.compile(r"若未指定时间[，,]?(?P<value>[^。\n]{2,160})[。]?")


def _aliases(name: str, raw: str | None) -> list[str]:
    values = [name]
    if raw:
        values.extend(re.split(r"[、,/，\s]+", raw))
    return list(dict.fromkeys(value.strip() for value in values if value.strip()))


@lru_cache(maxsize=1)
def catalog() -> list[dict]:
    formulas_by_document: dict[str, list[dict]] = {}
    for formula in formula_catalog():
        formulas_by_document.setdefault(formula["document"], []).append(formula)

    documents: list[tuple[str, int, str, str, str]] = []
    for path in sorted(DOCS_DIR.iterdir()):
        if path.is_file() and path.suffix.lower() in {".md", ".txt"}:
            raw = path.read_bytes()
            documents.append((path.name, 1, raw.decode("utf-8"), hashlib.sha256(raw).hexdigest(),
                              "trusted_builtin_business_document"))
    from .rag import UPLOAD_DIR
    from .ingest import load_persisted
    if UPLOAD_DIR.exists():
        for path in sorted(UPLOAD_DIR.glob("*.json")):
            document = load_persisted(path)
            if document is None:
                continue
            # Uploads are searchable knowledge by default.  They become
            # authoritative metric contracts only after the local operator
            # explicitly marks them as business-definition documents.
            if document.get("semantic_contract_enabled") is not True:
                continue
            for page in document.get("pages", []):
                documents.append((document["filename"], int(page.get("page", 1)), page.get("text", ""), document["sha256"],
                                  "local_operator_confirmed_business_document"))

    contracts: list[dict] = []
    for document_name, page, text, sha256, trust in documents:
        time_match = TIME_BASIS.search(text)
        unit_match = UNIT.search(text)
        scope_match = DEFAULT_SCOPE.search(text)
        definitions = list(DEFINITION.finditer(text))
        for match in definitions:
            canonical = match.group("name")
            aliases = _aliases(canonical, match.group("aliases"))
            # A same-named metric in another document may use a different
            # business definition.  Bind a formula only when it is extracted
            # from the exact same source document; cross-document conflicts
            # must be surfaced separately rather than silently merged.
            formulas = [item for item in formulas_by_document.get(document_name, [])
                        if any(item["name"] == alias or item["name"] in alias or alias in item["name"] for alias in aliases)]
            identity = f"{sha256}:{canonical}:{match.start()}"
            contracts.append({
                "id": hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24],
                "canonical_name": canonical,
                "aliases": aliases,
                "definition": match.group("definition").strip(),
                "formula": formulas[0]["expression"] if formulas else None,
                "parameters": formulas[0]["parameters"] if formulas else [],
                "formula_source": ({"document": formulas[0]["document"], "page": formulas[0]["page"],
                                    "sha256": formulas[0]["sha256"], "original_text": formulas[0]["original_text"]}
                                   if formulas else None),
                "time_basis": time_match.group("value").strip() if time_match else None,
                "unit": unit_match.group("value").strip() if unit_match else None,
                "default_time_scope": scope_match.group("value").strip() if scope_match else None,
                "document": document_name,
                "page": page,
                "sha256": sha256,
                "trust": trust,
                "original_text": match.group(0).strip(),
            })
    return contracts


def matching(question: str, contracts: list[dict] | None = None) -> list[dict]:
    """Match metric aliases, honoring an explicitly selected source document."""
    hits = []
    for contract in contracts if contracts is not None else catalog():
        matched = [alias for alias in contract["aliases"] if alias and alias in question]
        if matched:
            item = dict(contract)
            item["matched_aliases"] = sorted(matched, key=len, reverse=True)
            hits.append(item)
    explicit = [item for item in hits if item["document"] in question]
    return explicit or hits


def relevant(question: str) -> list[dict]:
    """Return only contracts named by the question, longest alias first."""
    hits = matching(question)
    return sorted(hits, key=lambda item: len(item["matched_aliases"][0]), reverse=True)


def conflict(question: str, contracts: list[dict] | None = None) -> list[dict]:
    """Return competing trusted definitions for one requested business term."""
    hits = matching(question, contracts)
    if len(hits) < 2:
        return []
    signatures = {
        (
            re.sub(r"\s+", "", item.get("definition") or ""),
            item.get("formula"), item.get("time_basis"), item.get("unit"),
            item.get("default_time_scope"),
        )
        for item in hits
    }
    return hits if len(signatures) > 1 else []


def invalidate() -> None:
    catalog.cache_clear()

