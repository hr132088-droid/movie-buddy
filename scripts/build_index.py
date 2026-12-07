"""Phase 3: Pre-build persistent ChromaDB vector index from data/processed/chunks.json."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import chromadb
import psutil
from chromadb.config import Settings

from app.embeddings import (
    COLLECTION_NAME,
    EMBEDDING_DIM,
    MODEL_NAME,
    embed_texts,
    get_chroma_dir,
)

DEFAULT_CHUNKS_PATH = ROOT_DIR / "data" / "processed" / "chunks.json"


def _rss_mb() -> float:
    """Return current process RSS memory in megabytes."""
    return round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2)


def build_index(
    chunks_path: Path = DEFAULT_CHUNKS_PATH,
    chroma_dir: Path | None = None,
    collection_name: str = COLLECTION_NAME,
    batch_size: int = 32,
    upsert_batch: int = 250,
    verbose: bool = True,
) -> dict[str, Any]:
    """Encode Phase 2 chunks with FastEmbed and persist to local ChromaDB."""
    if not chunks_path.exists():
        raise FileNotFoundError(
            f"Chunks file not found at {chunks_path}. Run Phase 2 build_chunks.py first."
        )

    target_dir = chroma_dir if chroma_dir is not None else get_chroma_dir()
    target_dir.mkdir(parents=True, exist_ok=True)

    with chunks_path.open("r", encoding="utf-8") as fh:
        chunks: list[dict[str, Any]] = json.load(fh)

    t0 = time.perf_counter()

    client = chromadb.PersistentClient(
        path=str(target_dir),
        settings=Settings(anonymized_telemetry=False),
    )

    existing = [c.name for c in client.list_collections()]
    if collection_name in existing:
        client.delete_collection(name=collection_name)

    collection = client.create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine", "embedding_model": MODEL_NAME},
    )

    total = len(chunks)
    for start in range(0, total, upsert_batch):
        end = min(start + upsert_batch, total)
        slice_chunks = chunks[start:end]
        ids = [c["id"] for c in slice_chunks]
        texts = [c["text"] for c in slice_chunks]
        metadatas = [c["metadata"] for c in slice_chunks]

        embeddings = embed_texts(texts, batch_size=batch_size)
        if embeddings and len(embeddings[0]) != EMBEDDING_DIM:
            raise ValueError(
                f"Expected {EMBEDDING_DIM}-d embeddings, got {len(embeddings[0])}"
            )

        collection.upsert(
            ids=ids,
            documents=texts,
            embeddings=embeddings,
            metadatas=metadatas,
        )
        if verbose:
            elapsed_now = round(time.perf_counter() - t0, 1)
            print(
                f"  Indexed {end}/{total} chunks ({elapsed_now}s, RSS={_rss_mb()} MB)",
                flush=True,
            )

    elapsed_s = round(time.perf_counter() - t0, 2)
    count = collection.count()
    if count != total:
        raise RuntimeError(
            f"ChromaDB count mismatch: expected {total}, got {count}"
        )

    return {
        "chroma_dir": str(target_dir),
        "collection_name": collection_name,
        "model": MODEL_NAME,
        "embedding_dim": EMBEDDING_DIM,
        "count": count,
        "elapsed_seconds": elapsed_s,
        "rss_mb": _rss_mb(),
    }


def main() -> None:
    """CLI entrypoint for Phase 3 vector index build."""
    stats = build_index()
    print(
        f"Built ChromaDB collection '{stats['collection_name']}' "
        f"with {stats['count']} vectors ({stats['embedding_dim']}-d, {stats['model']}) "
        f"in {stats['elapsed_seconds']}s."
    )
    print(f"ChromaDB path: {stats['chroma_dir']} | RSS: {stats['rss_mb']} MB")


if __name__ == "__main__":
    main()
