from app import dense_embedding
import numpy as np


def test_local_snapshot_is_preferred(tmp_path, monkeypatch):
    snapshot = tmp_path / "hub" / "models--BAAI--bge-small-zh-v1.5" / "snapshots" / "revision"
    snapshot.mkdir(parents=True)
    (snapshot / "config.json").write_text("{}")
    (snapshot / "modules.json").write_text("[]")
    monkeypatch.setattr(dense_embedding, "MODEL_CACHE", tmp_path)
    monkeypatch.setattr(dense_embedding, "MODEL_NAME", "BAAI/bge-small-zh-v1.5")
    assert dense_embedding._local_snapshot() == snapshot


def test_dimension_mismatch_falls_back_instead_of_crashing(monkeypatch):
    class Encoder:
        def encode(self, texts, normalize_embeddings=True):
            return np.ones((1, 4))
    monkeypatch.setattr(dense_embedding, "model", lambda: Encoder())
    monkeypatch.setattr(dense_embedding, "corpus_embeddings", lambda texts: np.empty((len(texts), 0)))
    assert dense_embedding.similarities("查询", ["证据"]) is None
