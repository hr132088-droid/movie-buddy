"""Phase 2 tests: chunking invariants, metadata types, and determinism."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from scripts.build_chunks import build_chunks

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "storage" / "catalog.db"
PROCESSED_DIR = ROOT_DIR / "data" / "processed"
CLEAN_DIR = ROOT_DIR / "data" / "clean"

REQUIRED_METADATA_KEYS = {
    "title_id",
    "title",
    "type",
    "language",
    "industry",
    "release_year",
    "era",
    "runtime_min",
    "length_bucket",
    "seasons",
    "binge_hours",
    "certification_in",
    "intensity",
    "free_to_watch",
    "rating",
    "vote_count",
    "popularity",
    "data_as_of",
    "platform_groups",
    "watch_with",
    "mood",
    "content_notes",
}


def _load_json(path: Path):
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def test_chunk_count_unique_ids_and_non_empty_text() -> None:
    """Verify exactly 3,000 chunks, unique title_id keys, and non-empty text."""
    chunks = _load_json(PROCESSED_DIR / "chunks.json")
    assert len(chunks) == 3000

    ids = [c["id"] for c in chunks]
    assert len(set(ids)) == 3000

    conn = sqlite3.connect(DB_PATH)
    try:
        db_ids = {r[0] for r in conn.execute("SELECT title_id FROM titles").fetchall()}
    finally:
        conn.close()
    assert set(ids) == db_ids

    for c in chunks:
        assert isinstance(c["text"], str) and c["text"].strip() != ""
        assert "None" not in c["text"]
        assert "nan" not in c["text"].lower().split()


def test_metadata_flat_primitive_types_and_no_none() -> None:
    """Verify every metadata value is str, int, float, or bool with zero Nones."""
    chunks = _load_json(PROCESSED_DIR / "chunks.json")
    for c in chunks:
        meta = c["metadata"]
        assert set(meta.keys()) == REQUIRED_METADATA_KEYS
        assert meta["title_id"] == c["id"]
        for key, val in meta.items():
            assert val is not None, f"Unexpected None in {c['id']}.{key}"
            assert type(val) in (str, int, float, bool), (
                f"Invalid metadata type for {c['id']}.{key}: {type(val)}"
            )
        for list_key in ("platform_groups", "watch_with", "mood", "content_notes"):
            s = meta[list_key]
            assert isinstance(s, str)
            if s:
                assert s.startswith("|") and s.endswith("|")


def test_sample_chunks_match_cleaned_data() -> None:
    """Verify sample movie and series chunks match Phase 1 cleaned records."""
    chunks_by_id = {c["id"]: c for c in _load_json(PROCESSED_DIR / "chunks.json")}
    cleaned_by_id = {
        t["title_id"]: t
        for t in _load_json(CLEAN_DIR / "titles_with_availability.json")
    }

    for tid in ("m_1726", "tv_1622"):
        chunk = chunks_by_id[tid]
        src = cleaned_by_id[tid]
        assert src["hook"] in chunk["text"]
        assert src["overview"] in chunk["text"]
        expected_moods = "|" + "|".join(
            sorted(m.strip().lower() for m in src["mood"].split(","))
        ) + "|"
        expected_platforms = "|" + "|".join(
            sorted({w["platform_group"].strip().lower() for w in src["where_to_watch"]})
        ) + "|"
        assert chunk["metadata"]["mood"] == expected_moods
        assert chunk["metadata"]["platform_groups"] == expected_platforms


def test_chunking_report_and_reproducibility(tmp_path: Path) -> None:
    """Verify chunking_report.json stats and deterministic re-run output."""
    report_disk = _load_json(PROCESSED_DIR / "chunking_report.json")
    assert report_disk["chunk_count"] == 3000
    assert report_disk["unique_id_count"] == 3000
    assert report_disk["empty_text_count"] == 0

    out1 = tmp_path / "run1"
    out2 = tmp_path / "run2"
    build_chunks(db_path=DB_PATH, out_dir=out1)
    build_chunks(db_path=DB_PATH, out_dir=out2)

    assert (out1 / "chunks.json").read_bytes() == (out2 / "chunks.json").read_bytes()
    assert (out1 / "chunks.json").read_bytes() == (PROCESSED_DIR / "chunks.json").read_bytes()
