"""Optional local Chinese dense embedding provider with safe sparse fallback."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import os
from dotenv import load_dotenv

load_dotenv()


MODEL_NAME = os.getenv("DENSE_EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5")
MODEL_CACHE = Path(__file__).resolve().parent.parent / "data" / "models" / "huggingface"


def _local_snapshot() -> Path | None:
    model_folder = "models--" + MODEL_NAME.replace("/", "--")
    snapshots = MODEL_CACHE / "hub" / model_folder / "snapshots"
    if not snapshots.exists():
        return None
    valid = [path for path in snapshots.iterdir() if (path / "config.json").exists() and (path / "modules.json").exists()]
    return max(valid, key=lambda path: path.stat().st_mtime) if valid else None


def enabled() -> bool:
    if os.getenv("PYTEST_CURRENT_TEST"):
        return False
    return os.getenv("DENSE_EMBEDDING_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}


@lru_cache(maxsize=1)
def model():
    if not enabled():
        return None
    os.environ.setdefault("HF_HOME", str(MODEL_CACHE))
    os.environ.setdefault("HF_ENDPOINT", os.getenv("HF_ENDPOINT", "https://hf-mirror.com"))
    try:
        from sentence_transformers import SentenceTransformer
        snapshot = _local_snapshot()
        if snapshot is not None:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            return SentenceTransformer(str(snapshot), device="cpu", local_files_only=True)
        return SentenceTransformer(MODEL_NAME, device="cpu", cache_folder=str(MODEL_CACHE))
    except Exception:
        return None


@lru_cache(maxsize=4)
def corpus_embeddings(texts: tuple[str, ...]):
    encoder = model()
    if encoder is None:
        return None
    return encoder.encode(list(texts), normalize_embeddings=True)


def similarities(query: str, texts: list[str]) -> list[float] | None:
    if not query.strip() or not texts:
        return None
    encoder = model()
    corpus = corpus_embeddings(tuple(texts))
    if encoder is None or corpus is None:
        return None
    try:
        query_batch = encoder.encode([query], normalize_embeddings=True)
        if getattr(corpus, "ndim", 0) != 2 or getattr(query_batch, "ndim", 0) != 2:
            return None
        if corpus.shape[0] != len(texts) or query_batch.shape[0] != 1:
            return None
        if corpus.shape[1] <= 0 or corpus.shape[1] != query_batch.shape[1]:
            return None
        query_vector = query_batch[0]
        return [float(value) for value in corpus @ query_vector]
    except (IndexError, TypeError, ValueError):
        # Dense retrieval is optional. A malformed local model result must not
        # break routing; sparse BM25/character n-grams remain auditable fallback.
        return None


def status() -> dict:
    encoder = model()
    return {"enabled": enabled(), "ready": encoder is not None, "model": MODEL_NAME, "device": "cpu", "source": "local snapshot" if _local_snapshot() else "remote/cache", "fallback": "character n-gram sparse vector"}
