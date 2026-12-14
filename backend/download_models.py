"""Download and smoke-test the optional local Chinese embedding model."""
from pathlib import Path
import os

cache = Path(__file__).resolve().parent / "data" / "models" / "huggingface"
os.environ.setdefault("HF_HOME", str(cache))
os.environ.setdefault("HF_ENDPOINT", os.getenv("HF_ENDPOINT", "https://hf-mirror.com"))
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")
from sentence_transformers import SentenceTransformer

name = os.getenv("DENSE_EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5")
model = SentenceTransformer(name, device="cpu")
vector = model.encode(["DataPilot 中文语义召回"], normalize_embeddings=True)
print({"model": name, "dimension": int(vector.shape[1]), "cache": str(cache), "status": "ready"})
