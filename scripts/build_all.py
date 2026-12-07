"""Offline build pipeline chaining Phase 1 (ingest) -> Phase 2 (chunks) -> Phase 3 (index)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.build_chunks import build_chunks
from scripts.build_index import build_index
from scripts.ingest_data import run_ingestion


def build_all() -> None:
    """Run all offline ingestion and indexing stages sequentially."""
    print("[1/3] Running Phase 1: ingest_data...")
    ingest_report = run_ingestion()
    counts = ingest_report["row_counts"]
    print(
        f"      -> {counts['titles_total']} titles, "
        f"{counts['where_to_watch_total']} where-to-watch rows"
    )

    print("[2/3] Running Phase 2: build_chunks...")
    chunk_report = build_chunks()
    print(f"      -> {chunk_report['chunk_count']} chunks built")

    print("[3/3] Running Phase 3: build_index...")
    index_stats = build_index()
    print(
        f"      -> {index_stats['count']} vectors indexed in {index_stats['elapsed_seconds']}s "
        f"(RSS: {index_stats['rss_mb']} MB)"
    )


if __name__ == "__main__":
    build_all()
