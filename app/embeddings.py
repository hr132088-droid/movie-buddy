"""Lazy-loaded FastEmbed ONNX embeddings with bounded in-memory query cache."""

from __future__ import annotations

import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from dotenv import load_dotenv

if TYPE_CHECKING:
    from fastembed import TextEmbedding

load_dotenv()

ROOT_DIR = Path(__file__).resolve().parent.parent
MODEL_NAME = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIM = 384
COLLECTION_NAME = "movie_buddy_titles"

_model_lock = threading.Lock()
_model: TextEmbedding | None = None


def get_cache_dir() -> Path:
    """Return local FastEmbed cache directory inside workspace storage."""
    env_dir = os.getenv("FASTEMBED_CACHE_DIR", "").strip()
    if env_dir:
        p = Path(env_dir)
        return p if p.is_absolute() else ROOT_DIR / p
    return ROOT_DIR / "storage" / "fastembed_cache"


def get_chroma_dir() -> Path:
    """Return persistent ChromaDB directory path."""
    env_dir = os.getenv("CHROMA_DIR", "storage/chroma").strip()
    p = Path(env_dir)
    return p if p.is_absolute() else ROOT_DIR / p


def get_embedding_model() -> TextEmbedding:
    """Lazy-load and reuse the singleton FastEmbed ONNX model."""
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                from fastembed import TextEmbedding

                cache_dir = get_cache_dir()
                cache_dir.mkdir(parents=True, exist_ok=True)
                has_local = any(cache_dir.glob("models--*"))
                _model = TextEmbedding(
                    model_name=MODEL_NAME,
                    cache_dir=str(cache_dir),
                    local_files_only=has_local,
                )
    return _model


def is_model_loaded() -> bool:
    """Return True if the lazy singleton embedding model has been initialized."""
    return _model is not None


def embed_texts(texts: list[str], batch_size: int = 32) -> list[list[float]]:
    """Batch-encode document texts into 384-d unit-normalized float vectors.

    Sorts by text length internally to minimize ONNX padding overhead, then
    restores the original input order.
    """
    if not texts:
        return []
    model = get_embedding_model()
    order = sorted(range(len(texts)), key=lambda idx: len(texts[idx]))
    sorted_texts = [texts[i] for i in order]
    sorted_vecs = [vec.tolist() for vec in model.embed(sorted_texts, batch_size=batch_size)]
    result: list[list[float]] = [[] for _ in range(len(texts))]
    for pos, orig_idx in enumerate(order):
        result[orig_idx] = sorted_vecs[pos]
    return result


@lru_cache(maxsize=256)
def _embed_query_cached(normalized_query: str) -> tuple[float, ...]:
    """Encode and cache a normalized query string as an immutable float tuple."""
    model = get_embedding_model()
    vec = next(model.embed([normalized_query]))
    return tuple(float(x) for x in vec.tolist())


def embed_query(query: str) -> list[float]:
    """Return cached 384-d embedding vector for a user query."""
    normalized = " ".join(query.strip().split())
    if not normalized:
        raise ValueError("Cannot embed an empty query.")
    return list(_embed_query_cached(normalized))


def query_cache_info():
    """Expose LRU cache statistics for tests and diagnostics."""
    return _embed_query_cached.cache_info()


def clear_query_cache() -> None:
    """Clear the in-memory query embedding cache."""
    _embed_query_cached.cache_clear()
