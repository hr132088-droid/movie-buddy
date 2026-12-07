"""Phase 3 tests: FastEmbed ONNX embeddings, ChromaDB index, cache, and RAM budget."""

from __future__ import annotations

import os
from pathlib import Path

import chromadb
import psutil
from chromadb.config import Settings

from app.embeddings import (
    COLLECTION_NAME,
    EMBEDDING_DIM,
    clear_query_cache,
    embed_query,
    get_chroma_dir,
    query_cache_info,
)
from scripts.build_index import build_index

ROOT_DIR = Path(__file__).resolve().parent.parent
SAMPLE_CHUNKS_PATH = ROOT_DIR / "data" / "processed" / "sample_chunks.json"
DATA_CHROMA_DIR = ROOT_DIR / "data" / "chroma"


def test_chroma_collection_count_and_config() -> None:
    """Verify persistent ChromaDB in storage/chroma and data/chroma has 3,000 vectors."""
    for path in (get_chroma_dir(), DATA_CHROMA_DIR):
        assert path.exists(), f"Missing ChromaDB directory: {path}"
        client = chromadb.PersistentClient(
            path=str(path),
            settings=Settings(anonymized_telemetry=False),
        )
        collection = client.get_collection(COLLECTION_NAME)
        assert collection.count() == 3000
        assert collection.metadata.get("hnsw:space") == "cosine"


def test_embed_query_dimension_and_lru_cache() -> None:
    """Verify 384-d query embedding and in-memory LRU cache behavior."""
    clear_query_cache()
    vec1 = embed_query("light hearted college friendship comedy")
    vec2 = embed_query("  light hearted   college friendship comedy  ")

    assert len(vec1) == EMBEDDING_DIM
    assert all(isinstance(v, float) for v in vec1)
    assert vec1 == vec2

    info = query_cache_info()
    assert info.misses == 1
    assert info.hits == 1


def test_similarity_query_and_runtime_rss_budget() -> None:
    """Verify ChromaDB retrieval works offline and runtime RSS stays under 512 MB."""
    client = chromadb.PersistentClient(
        path=str(get_chroma_dir()),
        settings=Settings(anonymized_telemetry=False),
    )
    collection = client.get_collection(COLLECTION_NAME)

    vec = embed_query("college friendship comedy")
    res = collection.query(
        query_embeddings=[vec],
        n_results=5,
        include=["metadatas", "distances"],
    )

    ids = res["ids"][0]
    metadatas = res["metadatas"][0]
    assert len(ids) == 5
    assert len(set(ids)) == 5
    for tid, meta in zip(ids, metadatas):
        assert meta["title_id"] == tid
        assert isinstance(meta["title"], str) and meta["title"]
        assert isinstance(meta["platform_groups"], str)

    rss_mb = psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
    assert rss_mb < 512.0, f"Runtime RSS exceeded 512 MB: {rss_mb:.2f} MB"


def test_build_index_idempotent_on_sample(tmp_path: Path) -> None:
    """Verify running build_index twice rebuilds cleanly without duplicate vectors."""
    target = tmp_path / "chroma"
    stats1 = build_index(
        chunks_path=SAMPLE_CHUNKS_PATH,
        chroma_dir=target,
        collection_name="test_sample_titles",
        verbose=False,
    )
    stats2 = build_index(
        chunks_path=SAMPLE_CHUNKS_PATH,
        chroma_dir=target,
        collection_name="test_sample_titles",
        verbose=False,
    )
    assert stats1["count"] == 6
    assert stats2["count"] == 6
