"""Phase 1 tests: dataset ingestion, cleaning invariants, and SQLite/JSON parity."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from scripts.ingest_data import normalize_alias, run_ingestion

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "storage" / "catalog.db"
CLEAN_DIR = ROOT_DIR / "data" / "clean"


def _load_json(name: str):
    with (CLEAN_DIR / name).open("r", encoding="utf-8") as fh:
        return json.load(fh)


def test_row_counts_and_types() -> None:
    """Verify exact cleaned counts and JSON native types."""
    titles = _load_json("titles_clean.json")
    where = _load_json("where_to_watch_clean.json")
    nested = _load_json("titles_with_availability.json")
    sample = _load_json("sample_titles.json")

    assert len(titles) == 3000
    assert sum(1 for t in titles if t["type"] == "Movie") == 2477
    assert sum(1 for t in titles if t["type"] == "Series") == 523
    assert len(where) == 8886
    assert len(nested) == 3000
    assert len(sample) == 10
    assert sum(1 for s in sample if s["type"] == "Movie") == 5
    assert sum(1 for s in sample if s["type"] == "Series") == 5

    for t in titles:
        assert isinstance(t["release_year"], int)
        assert isinstance(t["vote_count"], int)
        assert isinstance(t["free_to_watch"], bool)
        assert isinstance(t["has_plot"], bool)
        if t["runtime_min"] is not None:
            assert isinstance(t["runtime_min"], int)
        if t["type"] == "Movie":
            assert t["seasons"] is None
            assert t["episodes"] is None
            assert t["binge_hours"] is None
            assert t["status"] is None


def test_certificates_cleaned_and_no_blanks() -> None:
    """Verify zero blank certification_in values and variant cleanup."""
    titles = _load_json("titles_clean.json")
    certs = [t["certification_in"] for t in titles]

    assert all(isinstance(c, str) and c.strip() != "" for c in certs)
    assert "UA " not in certs
    assert "U/A" not in certs
    assert certs.count("Unknown") == 1226
    assert certs.count("UA") == 542


def test_where_to_watch_integrity_and_preserved_fields() -> None:
    """Verify no orphan availability rows and preserved platform/access/date fields."""
    titles = _load_json("titles_clean.json")
    where = _load_json("where_to_watch_clean.json")
    title_ids = {t["title_id"] for t in titles}

    assert all(w["title_id"] in title_ids for w in where)
    assert {w["region"] for w in where} == {"IN"}
    assert {w["as_of"] for w in where} == {"2026-11-21"}
    assert {w["access_type"] for w in where} == {
        "Subscription",
        "Free",
        "Free with ads",
        "Rent",
        "Buy",
    }
    assert len({w["platform_group"] for w in where}) == 22


def test_sqlite_matches_json_exactly() -> None:
    """Verify SQLite catalog.db matches JSON files row-for-row and column-for-column."""
    titles_json = _load_json("titles_clean.json")
    where_json = _load_json("where_to_watch_clean.json")
    aliases_json = _load_json("title_aliases.json")

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        sql_titles = [dict(r) for r in conn.execute("SELECT * FROM titles").fetchall()]
        sql_where = [
            {k: r[k] for k in where_json[0].keys()}
            for r in conn.execute("SELECT * FROM where_to_watch ORDER BY id").fetchall()
        ]
        sql_aliases = {
            r["alias"]: r["title_id"]
            for r in conn.execute("SELECT alias, title_id FROM title_aliases").fetchall()
        }
        orphan_count = conn.execute(
            """
            SELECT COUNT(*) FROM where_to_watch w
            LEFT JOIN titles t ON w.title_id = t.title_id
            WHERE t.title_id IS NULL
            """
        ).fetchone()[0]
    finally:
        conn.close()

    assert orphan_count == 0
    assert len(sql_titles) == len(titles_json)
    assert len(sql_where) == len(where_json)
    assert sql_aliases == aliases_json

    for row in sql_titles:
        row["free_to_watch"] = bool(row["free_to_watch"])
        row["has_plot"] = bool(row["has_plot"])

    assert sql_titles == titles_json
    assert sql_where == where_json


def test_aliases_normalized_and_utf8_readable() -> None:
    """Verify alias normalization and non-ASCII script preservation."""
    aliases = _load_json("title_aliases.json")
    titles = _load_json("titles_clean.json")

    assert aliases[normalize_alias("Iron Man")] == "m_1726"
    assert aliases[normalize_alias("Avengers: Endgame")] == "m_299534"
    assert all(k == normalize_alias(k) and k != "" for k in aliases)
    assert any(
        any(ord(ch) > 127 for ch in (t.get("original_title") or ""))
        for t in titles
    )


def test_idempotent_rerun(tmp_path: Path) -> None:
    """Running ingestion twice produces identical counts with no duplicates."""
    db_path = tmp_path / "catalog.db"
    clean_dir = tmp_path / "clean"

    report1 = run_ingestion(db_path=db_path, clean_dir=clean_dir)
    report2 = run_ingestion(db_path=db_path, clean_dir=clean_dir)

    assert report1["row_counts"] == report2["row_counts"]

    conn = sqlite3.connect(db_path)
    try:
        t_cnt = conn.execute("SELECT COUNT(*) FROM titles").fetchone()[0]
        w_cnt = conn.execute("SELECT COUNT(*) FROM where_to_watch").fetchone()[0]
        a_cnt = conn.execute("SELECT COUNT(*) FROM title_aliases").fetchone()[0]
    finally:
        conn.close()

    assert t_cnt == 3000
    assert w_cnt == 8886
    assert a_cnt == report2["row_counts"]["title_aliases_total"]
