"""Phase 2: Build one embedding-ready chunk and flat metadata dict per title.

Reads cleaned data from storage/catalog.db (never the Excel workbook) and writes
artifacts to data/processed/ without running embeddings or touching ChromaDB.
"""

from __future__ import annotations

import json
import os
import sqlite3
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT_DIR / os.getenv("LOOKUP_PATH", "storage/catalog.db")
DEFAULT_OUT_DIR = ROOT_DIR / "data" / "processed"

INT_SENTINEL = -1
FLOAT_SENTINEL = -1.0
STR_SENTINEL = ""


def _delimited_list(values: list[str]) -> str:
    """Format unique lowercase tokens as '|a|b|' or '' when empty."""
    cleaned = sorted({v.strip().lower() for v in values if v and v.strip()})
    if not cleaned:
        return ""
    return "|" + "|".join(cleaned) + "|"


def _split_delimited(raw: str | None) -> str:
    """Split a comma-separated field into '|tok1|tok2|' format."""
    if not raw:
        return ""
    return _delimited_list(raw.split(","))


def build_embedding_text(title_row: dict[str, Any]) -> str:
    """Build consistent, filter-free semantic text for one title.

    Field order: Title (year), Genres, Mood, Themes, Hook (if distinct from
    overview), Overview, Keywords. Empty fields are skipped cleanly.
    """
    parts: list[str] = [f"{title_row['title']} ({title_row['release_year']})"]

    if title_row.get("genres"):
        parts.append(f"Genres: {title_row['genres']}")
    if title_row.get("mood"):
        parts.append(f"Mood: {title_row['mood']}")
    if title_row.get("themes"):
        parts.append(f"Themes: {title_row['themes']}")

    hook = title_row.get("hook")
    overview = title_row.get("overview")
    if hook and hook != overview:
        parts.append(hook)
    if overview:
        parts.append(overview)
    if title_row.get("keywords"):
        parts.append(f"Keywords: {title_row['keywords']}")

    return ". ".join(parts)


def build_metadata(
    title_row: dict[str, Any],
    platform_groups: list[str],
    sentinel_counts: Counter[str],
) -> dict[str, str | int | float | bool]:
    """Build flat ChromaDB-safe metadata dict with zero None values."""
    runtime_min = title_row.get("runtime_min")
    if runtime_min is None:
        runtime_min = INT_SENTINEL
        sentinel_counts["runtime_min (-1)"] += 1

    length_bucket = title_row.get("length_bucket")
    if not length_bucket:
        length_bucket = STR_SENTINEL
        sentinel_counts["length_bucket ('')"] += 1

    seasons = title_row.get("seasons")
    if seasons is None:
        seasons = INT_SENTINEL
        sentinel_counts["seasons (-1)"] += 1

    binge_hours = title_row.get("binge_hours")
    if binge_hours is None:
        binge_hours = FLOAT_SENTINEL
        sentinel_counts["binge_hours (-1.0)"] += 1

    rating = title_row.get("rating")
    if rating is None:
        rating = FLOAT_SENTINEL
        sentinel_counts["rating (-1.0)"] += 1

    content_notes_str = _split_delimited(title_row.get("content_notes"))
    if content_notes_str == "":
        sentinel_counts["content_notes ('')"] += 1

    return {
        "title_id": str(title_row["title_id"]),
        "title": str(title_row["title"]),
        "type": str(title_row["type"]),
        "language": str(title_row["language"]),
        "industry": str(title_row["industry"]),
        "release_year": int(title_row["release_year"]),
        "era": str(title_row["era"]),
        "runtime_min": int(runtime_min),
        "length_bucket": str(length_bucket),
        "seasons": int(seasons),
        "binge_hours": float(binge_hours),
        "certification_in": str(title_row["certification_in"]),
        "intensity": str(title_row["intensity"]),
        "free_to_watch": bool(title_row["free_to_watch"]),
        "rating": float(rating),
        "vote_count": int(title_row["vote_count"]),
        "popularity": float(title_row["popularity"]),
        "data_as_of": str(title_row["data_as_of"]),
        "platform_groups": _delimited_list(platform_groups),
        "watch_with": _split_delimited(title_row.get("watch_with")),
        "mood": _split_delimited(title_row.get("mood")),
        "content_notes": content_notes_str,
    }


def _load_cleaned_from_sqlite(
    db_path: Path,
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """Read cleaned titles and platform_groups from Phase 1 SQLite catalog."""
    if not db_path.exists():
        raise FileNotFoundError(
            f"Cleaned SQLite catalog not found at {db_path}. Run Phase 1 ingest_data.py first."
        )

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        titles = [dict(row) for row in conn.execute("SELECT * FROM titles").fetchall()]
        platforms_by_id: dict[str, list[str]] = defaultdict(list)
        for row in conn.execute(
            "SELECT title_id, platform_group FROM where_to_watch"
        ).fetchall():
            platforms_by_id[row["title_id"]].append(row["platform_group"])
    finally:
        conn.close()

    for t in titles:
        t["free_to_watch"] = bool(t["free_to_watch"])
        t["has_plot"] = bool(t["has_plot"])

    return titles, platforms_by_id


def _write_json(path: Path, data: Any) -> None:
    """Write deterministic pretty-printed UTF-8 JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def build_chunks(
    db_path: Path = DEFAULT_DB_PATH,
    out_dir: Path = DEFAULT_OUT_DIR,
) -> dict[str, Any]:
    """Generate chunks.json, sample_chunks.json, and chunking_report.json."""
    titles, platforms_by_id = _load_cleaned_from_sqlite(db_path)

    chunks: list[dict[str, Any]] = []
    empty_field_counts: Counter[str] = Counter()
    sentinel_counts: Counter[str] = Counter()
    lengths: list[int] = []
    word_counts: list[int] = []

    optional_text_fields = (
        "genres",
        "mood",
        "themes",
        "hook",
        "overview",
        "keywords",
        "content_notes",
        "length_bucket",
    )

    for row in titles:
        for f in optional_text_fields:
            if not row.get(f):
                empty_field_counts[f] += 1

        text = build_embedding_text(row)
        metadata = build_metadata(
            row, platforms_by_id.get(row["title_id"], []), sentinel_counts
        )
        chunks.append(
            {
                "id": row["title_id"],
                "text": text,
                "metadata": metadata,
            }
        )
        lengths.append(len(text))
        word_counts.append(len(text.split()))

    sample_movies = [c for c in chunks if c["metadata"]["type"] == "Movie"][:3]
    sample_series = [c for c in chunks if c["metadata"]["type"] == "Series"][:3]
    sample_chunks = sample_movies + sample_series

    ranked_by_len = sorted(chunks, key=lambda c: len(c["text"]))
    report = {
        "strategy": "Option A: One chunk per title (id = title_id)",
        "source": str(db_path.relative_to(ROOT_DIR)).replace("\\", "/"),
        "chunk_count": len(chunks),
        "unique_id_count": len({c["id"] for c in chunks}),
        "empty_text_count": sum(1 for c in chunks if not c["text"].strip()),
        "text_length_chars": {
            "min": min(lengths),
            "avg": round(statistics.mean(lengths), 2),
            "median": statistics.median(lengths),
            "max": max(lengths),
        },
        "text_length_words": {
            "min": min(word_counts),
            "avg": round(statistics.mean(word_counts), 2),
            "max": max(word_counts),
        },
        "shortest_chunks": [
            {"id": c["id"], "title": c["metadata"]["title"], "chars": len(c["text"])}
            for c in ranked_by_len[:3]
        ],
        "longest_chunks": [
            {"id": c["id"], "title": c["metadata"]["title"], "chars": len(c["text"])}
            for c in ranked_by_len[-3:]
        ],
        "empty_source_fields_count": dict(sorted(empty_field_counts.items())),
        "metadata_sentinels": {
            "rules": {
                "runtime_min": INT_SENTINEL,
                "seasons": INT_SENTINEL,
                "binge_hours": FLOAT_SENTINEL,
                "rating": FLOAT_SENTINEL,
                "length_bucket": STR_SENTINEL,
                "content_notes": STR_SENTINEL,
            },
            "counts": dict(sorted(sentinel_counts.items())),
        },
        "metadata_keys": list(chunks[0]["metadata"].keys()) if chunks else [],
    }

    _write_json(out_dir / "chunks.json", chunks)
    _write_json(out_dir / "sample_chunks.json", sample_chunks)
    _write_json(out_dir / "chunking_report.json", report)

    return report


def main() -> None:
    """CLI entrypoint for Phase 2 chunk generation."""
    report = build_chunks()
    chars = report["text_length_chars"]
    print(
        f"Built {report['chunk_count']} chunks ({report['unique_id_count']} unique IDs, "
        f"{report['empty_text_count']} empty texts)."
    )
    print(
        f"Text length (chars): min={chars['min']}, avg={chars['avg']}, "
        f"median={chars['median']}, max={chars['max']}"
    )
    print(f"Sentinels used: {report['metadata_sentinels']['counts']}")
    print(f"Wrote artifacts -> {DEFAULT_OUT_DIR}")


if __name__ == "__main__":
    main()
