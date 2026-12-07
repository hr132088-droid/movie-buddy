"""Phase 1: Offline ingestion and cleaning of data/movie_buddy_starter_3000.xlsx.

Reads the Titles and Where to watch sheets once, cleans and validates values
without inventing missing data (except empty certification_in -> "Unknown"),
and writes identical records to:
  1. storage/catalog.db (SQLite single source of truth)
  2. data/clean/*.json (UTF-8, indent=2 human-readable learning copies)
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import openpyxl
from dotenv import load_dotenv

load_dotenv()

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_XLSX_PATH = ROOT_DIR / "data" / "movie_buddy_starter_3000.xlsx"
DEFAULT_DB_PATH = ROOT_DIR / os.getenv("LOOKUP_PATH", "storage/catalog.db")
DEFAULT_CLEAN_DIR = ROOT_DIR / "data" / "clean"

INT_COLS = ("release_year", "runtime_min", "seasons", "episodes", "vote_count")
FLOAT_COLS = ("rating", "popularity", "binge_hours")
BOOL_COLS = ("free_to_watch", "has_plot")


def _clean_str(value: Any) -> str | None:
    """Return stripped string or None if empty."""
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _to_int(value: Any, col: str, row_id: str, stats: Counter[str]) -> int | None:
    """Convert whole-number values (including float strings like '2008.0') to int."""
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return None
    if isinstance(value, bool):
        raise ValueError(f"Unexpected bool in int column {col} for {row_id}: {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f"Non-integer float in {col} for {row_id}: {value!r}")
        stats[f"int_converted_{col}"] += 1
        return int(value)
    parsed = float(str(value).strip())
    if not parsed.is_integer():
        raise ValueError(f"Non-integer string in {col} for {row_id}: {value!r}")
    stats[f"int_converted_{col}"] += 1
    return int(parsed)


def _to_float(value: Any, col: str, row_id: str) -> float | None:
    """Convert numeric values to float, leaving blanks as None."""
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return float(str(value).strip())


def _to_bool(value: Any, col: str, row_id: str, stats: Counter[str]) -> bool:
    """Convert boolean or 0/1 flags to Python bool."""
    if isinstance(value, bool):
        stats[f"bool_native_{col}"] += 1
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        stats[f"bool_converted_{col}"] += 1
        return bool(int(value))
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in ("1", "true", "yes"):
            stats[f"bool_converted_{col}"] += 1
            return True
        if norm in ("0", "false", "no"):
            stats[f"bool_converted_{col}"] += 1
            return False
    raise ValueError(f"Invalid boolean in {col} for {row_id}: {value!r}")


def _clean_certification(
    value: Any,
    row_id: str,
    before_counts: Counter[str],
    fixed_variants: list[dict[str, str]],
) -> str:
    """Normalize certification_in: blank -> 'Unknown', tidy 'UA ' / 'U/A' variants."""
    raw_label = "<BLANK>" if (value is None or str(value).strip() == "") else repr(value)
    before_counts[raw_label] += 1

    if value is None or str(value).strip() == "":
        return "Unknown"

    raw_str = str(value)
    stripped = raw_str.strip()
    if stripped == "U/A":
        fixed_variants.append({"title_id": row_id, "from": raw_str, "to": "UA"})
        return "UA"
    if raw_str != stripped:
        fixed_variants.append({"title_id": row_id, "from": raw_str, "to": stripped})
    return stripped


def normalize_alias(text: str | None) -> str:
    """Return lowercase, punctuation-stripped alias for exact dataset lookup."""
    if not text:
        return ""
    cleaned = "".join(ch if (ch.isalnum() or ch.isspace()) else " " for ch in text.lower())
    return " ".join(cleaned.split())


def _read_sheet(ws: openpyxl.worksheet.worksheet.Worksheet) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Read header and non-empty data rows from a worksheet."""
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return [], []
    headers = [str(h).strip() for h in rows[0]]
    data_rows = [
        r for r in rows[1:] if any(v is not None and str(v).strip() != "" for v in r)
    ]
    return headers, data_rows


def clean_workbook(
    xlsx_path: Path = DEFAULT_XLSX_PATH,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, str],
    dict[str, Any],
]:
    """Load and clean Titles and Where to watch sheets from the Excel workbook."""
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    t_headers, t_raw_rows = _read_sheet(wb["Titles"])
    w_headers, w_raw_rows = _read_sheet(wb["Where to watch"])
    wb.close()

    stats: Counter[str] = Counter()
    cert_before: Counter[str] = Counter()
    cert_fixed_variants: list[dict[str, str]] = []
    null_counts: Counter[str] = Counter()
    watch_with_tokens: Counter[str] = Counter()

    titles_clean: list[dict[str, Any]] = []
    title_ids_seen: set[str] = set()

    for raw in t_raw_rows:
        row_dict = dict(zip(t_headers, raw))
        title_id = _clean_str(row_dict.get("title_id"))
        if not title_id:
            raise ValueError(f"Encountered Titles row without title_id: {row_dict}")
        if title_id in title_ids_seen:
            raise ValueError(f"Duplicate title_id in Titles: {title_id}")
        title_ids_seen.add(title_id)

        cleaned: dict[str, Any] = {}
        for col in t_headers:
            val = row_dict.get(col)
            if col == "certification_in":
                cleaned_val: Any = _clean_certification(val, title_id, cert_before, cert_fixed_variants)
            elif col in INT_COLS:
                cleaned_val = _to_int(val, col, title_id, stats)
            elif col in FLOAT_COLS:
                cleaned_val = _to_float(val, col, title_id)
            elif col in BOOL_COLS:
                cleaned_val = _to_bool(val, col, title_id, stats)
            else:
                cleaned_val = _clean_str(val)

            if cleaned_val is None:
                null_counts[col] += 1
            cleaned[col] = cleaned_val

        if cleaned.get("watch_with"):
            for tok in cleaned["watch_with"].split(","):
                t_tok = tok.strip()
                if t_tok:
                    watch_with_tokens[t_tok] += 1

        titles_clean.append(cleaned)

    where_clean: list[dict[str, Any]] = []
    orphan_wtw: list[dict[str, Any]] = []
    availability_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for raw in w_raw_rows:
        row_dict = dict(zip(w_headers, raw))
        cleaned_w = {col: _clean_str(row_dict.get(col)) for col in w_headers}
        tid = cleaned_w.get("title_id")
        if not tid or tid not in title_ids_seen:
            orphan_wtw.append(cleaned_w)
            continue
        where_clean.append(cleaned_w)
        availability_by_id[tid].append(cleaned_w)

    if orphan_wtw:
        raise ValueError(f"Found {len(orphan_wtw)} orphan Where to watch rows: {orphan_wtw[:3]}")

    titles_with_availability: list[dict[str, Any]] = []
    titles_without_wtw = 0
    for title in titles_clean:
        avail = availability_by_id.get(title["title_id"], [])
        if not avail:
            titles_without_wtw += 1
        combined = dict(title)
        combined["where_to_watch"] = avail
        titles_with_availability.append(combined)

    # Build lowercase, punctuation-stripped alias map (alias -> title_id).
    # Sort descending by vote_count, popularity so bare collisions deterministically
    # favor the most-watched entry while year-qualified aliases preserve every entry.
    ranked_for_alias = sorted(
        titles_clean,
        key=lambda t: (
            t.get("vote_count") or 0,
            t.get("popularity") or 0.0,
            t["title_id"],
        ),
        reverse=True,
    )
    alias_candidates: dict[str, list[dict[str, Any]]] = defaultdict(list)
    title_aliases: dict[str, str] = {}

    for t in ranked_for_alias:
        base_aliases = []
        for field in ("title", "original_title"):
            norm = normalize_alias(t.get(field))
            if norm and norm not in base_aliases:
                base_aliases.append(norm)
        for norm in base_aliases:
            alias_candidates[norm].append(
                {
                    "title_id": t["title_id"],
                    "title": t["title"],
                    "release_year": t["release_year"],
                    "language": t["language"],
                    "type": t["type"],
                }
            )
            if norm not in title_aliases:
                title_aliases[norm] = t["title_id"]
            if t.get("release_year") is not None:
                year_alias = f"{norm} {t['release_year']}"
                if year_alias not in title_aliases:
                    title_aliases[year_alias] = t["title_id"]

    alias_collisions = {k: v for k, v in alias_candidates.items() if len(v) > 1}

    cert_after = Counter(t["certification_in"] for t in titles_clean)
    type_counts = Counter(t["type"] for t in titles_clean)
    blank_len_by_type = Counter(
        t["type"] for t in titles_clean if t.get("length_bucket") is None
    )

    report = {
        "source_file": str(xlsx_path.relative_to(ROOT_DIR)).replace("\\", "/"),
        "row_counts": {
            "titles_total": len(titles_clean),
            "movies": type_counts.get("Movie", 0),
            "series": type_counts.get("Series", 0),
            "where_to_watch_total": len(where_clean),
            "titles_with_availability": len(titles_with_availability),
            "orphan_where_to_watch": len(orphan_wtw),
            "titles_without_availability": titles_without_wtw,
            "title_aliases_total": len(title_aliases),
        },
        "certification_in": {
            "blanks_turned_unknown": cert_before.get("<BLANK>", 0),
            "variants_fixed_count": len(cert_fixed_variants),
            "variants_fixed": cert_fixed_variants,
            "counts_before_cleaning": dict(sorted(cert_before.items())),
            "counts_after_cleaning": dict(sorted(cert_after.items())),
        },
        "conversions": dict(sorted(stats.items())),
        "null_counts_by_column": dict(sorted(null_counts.items())),
        "blank_length_bucket": {
            "total": sum(blank_len_by_type.values()),
            "by_type": dict(blank_len_by_type),
        },
        "flags_summary": {
            "free_to_watch_true": sum(1 for t in titles_clean if t["free_to_watch"] is True),
            "free_to_watch_false": sum(1 for t in titles_clean if t["free_to_watch"] is False),
            "has_plot_true": sum(1 for t in titles_clean if t["has_plot"] is True),
            "has_plot_false": sum(1 for t in titles_clean if t["has_plot"] is False),
        },
        "where_to_watch_summary": {
            "platform_group_count": len({w["platform_group"] for w in where_clean}),
            "platform_group_counts": dict(
                Counter(w["platform_group"] for w in where_clean).most_common()
            ),
            "access_type_counts": dict(
                Counter(w["access_type"] for w in where_clean).most_common()
            ),
            "region_counts": dict(Counter(w["region"] for w in where_clean)),
            "as_of_counts": dict(Counter(w["as_of"] for w in where_clean)),
        },
        "anomalies_and_notes": {
            "watch_with_tokens": dict(watch_with_tokens.most_common()),
            "duplicate_alias_groups_count": len(alias_collisions),
            "duplicate_alias_groups_sample": dict(list(alias_collisions.items())[:15]),
            "titles_missing_rating_zero_votes": sum(
                1 for t in titles_clean if t["rating"] is None
            ),
            "titles_missing_poster_url": sum(
                1 for t in titles_clean if t["poster_url"] is None
            ),
            "titles_missing_imdb_url": sum(
                1 for t in titles_clean if t["imdb_url"] is None
            ),
        },
    }

    return titles_clean, where_clean, titles_with_availability, title_aliases, report


def write_sqlite(
    db_path: Path,
    titles_clean: list[dict[str, Any]],
    where_clean: list[dict[str, Any]],
    title_aliases: dict[str, str],
) -> None:
    """Write cleaned records atomically to SQLite (rebuilds cleanly on re-run)."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_suffix(".db.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    conn = sqlite3.connect(tmp_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute(
            """
            CREATE TABLE titles (
                title_id TEXT PRIMARY KEY,
                type TEXT NOT NULL,
                title TEXT NOT NULL,
                original_title TEXT,
                language TEXT NOT NULL,
                industry TEXT NOT NULL,
                origin_country TEXT,
                release_year INTEGER NOT NULL,
                era TEXT NOT NULL,
                runtime_min INTEGER,
                length_bucket TEXT,
                seasons INTEGER,
                episodes INTEGER,
                binge_hours REAL,
                status TEXT,
                certification_in TEXT NOT NULL,
                genres TEXT,
                keywords TEXT,
                mood TEXT,
                themes TEXT,
                intensity TEXT,
                watch_with TEXT,
                content_notes TEXT,
                hook TEXT,
                overview TEXT,
                director_or_creator TEXT,
                top_cast TEXT,
                rating REAL,
                vote_count INTEGER NOT NULL,
                popularity REAL NOT NULL,
                streaming_in TEXT,
                free_to_watch INTEGER NOT NULL CHECK (free_to_watch IN (0, 1)),
                watch_page_url TEXT,
                poster_url TEXT,
                tmdb_url TEXT NOT NULL,
                imdb_url TEXT,
                has_plot INTEGER NOT NULL CHECK (has_plot IN (0, 1)),
                search_text TEXT NOT NULL,
                data_as_of TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE where_to_watch (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title_id TEXT NOT NULL,
                title TEXT NOT NULL,
                platform TEXT NOT NULL,
                platform_group TEXT NOT NULL,
                access_type TEXT NOT NULL,
                region TEXT NOT NULL,
                as_of TEXT NOT NULL,
                FOREIGN KEY (title_id) REFERENCES titles(title_id)
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE title_aliases (
                alias TEXT PRIMARY KEY,
                title_id TEXT NOT NULL,
                FOREIGN KEY (title_id) REFERENCES titles(title_id)
            );
            """
        )

        title_cols = list(titles_clean[0].keys())
        placeholders = ", ".join(["?"] * len(title_cols))
        col_list = ", ".join(title_cols)
        title_rows_sql = [
            tuple(
                int(row[c]) if isinstance(row[c], bool) else row[c]
                for c in title_cols
            )
            for row in titles_clean
        ]
        conn.executemany(
            f"INSERT INTO titles ({col_list}) VALUES ({placeholders})",
            title_rows_sql,
        )

        w_cols = list(where_clean[0].keys())
        w_placeholders = ", ".join(["?"] * len(w_cols))
        w_col_list = ", ".join(w_cols)
        conn.executemany(
            f"INSERT INTO where_to_watch ({w_col_list}) VALUES ({w_placeholders})",
            [tuple(row[c] for c in w_cols) for row in where_clean],
        )

        conn.executemany(
            "INSERT INTO title_aliases (alias, title_id) VALUES (?, ?)",
            list(title_aliases.items()),
        )

        conn.execute("CREATE INDEX idx_titles_type ON titles(type);")
        conn.execute("CREATE INDEX idx_titles_language ON titles(language);")
        conn.execute("CREATE INDEX idx_titles_cert ON titles(certification_in);")
        conn.execute("CREATE INDEX idx_titles_free ON titles(free_to_watch);")
        conn.execute("CREATE INDEX idx_wtw_title_id ON where_to_watch(title_id);")
        conn.execute("CREATE INDEX idx_wtw_platform_group ON where_to_watch(platform_group);")
        conn.execute("CREATE INDEX idx_wtw_access_type ON where_to_watch(access_type);")
        conn.execute(
            """
            CREATE VIRTUAL TABLE titles_fts USING fts5(
                title_id UNINDEXED,
                title,
                keywords,
                genres,
                overview,
                tokenize='porter unicode61'
            );
            """
        )
        conn.execute(
            """
            INSERT INTO titles_fts (title_id, title, keywords, genres, overview)
            SELECT
                title_id,
                title,
                COALESCE(keywords, ''),
                COALESCE(genres, ''),
                COALESCE(overview, '')
            FROM titles;
            """
        )
        conn.commit()
    finally:
        conn.close()

    tmp_path.replace(db_path)


def _write_json(path: Path, data: Any) -> None:
    """Write pretty-printed UTF-8 JSON preserving non-ASCII scripts."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def run_ingestion(
    xlsx_path: Path = DEFAULT_XLSX_PATH,
    db_path: Path = DEFAULT_DB_PATH,
    clean_dir: Path = DEFAULT_CLEAN_DIR,
) -> dict[str, Any]:
    """Run full Phase 1 cleaning, SQLite persistence, and JSON export."""
    (
        titles_clean,
        where_clean,
        titles_with_availability,
        title_aliases,
        report,
    ) = clean_workbook(xlsx_path)

    write_sqlite(db_path, titles_clean, where_clean, title_aliases)

    sample_movies = [t for t in titles_with_availability if t["type"] == "Movie"][:5]
    sample_series = [t for t in titles_with_availability if t["type"] == "Series"][:5]
    sample_titles = sample_movies + sample_series

    _write_json(clean_dir / "titles_clean.json", titles_clean)
    _write_json(clean_dir / "where_to_watch_clean.json", where_clean)
    _write_json(clean_dir / "titles_with_availability.json", titles_with_availability)
    _write_json(clean_dir / "title_aliases.json", title_aliases)
    _write_json(clean_dir / "sample_titles.json", sample_titles)
    _write_json(clean_dir / "cleaning_report.json", report)

    return report


def main() -> None:
    """CLI entrypoint for offline Phase 1 data ingestion."""
    report = run_ingestion()
    counts = report["row_counts"]
    certs = report["certification_in"]
    print(
        f"Ingested {counts['titles_total']} titles "
        f"({counts['movies']} movies, {counts['series']} series) "
        f"and {counts['where_to_watch_total']} where-to-watch rows."
    )
    print(
        f"Certificates: {certs['blanks_turned_unknown']} blanks -> 'Unknown', "
        f"{certs['variants_fixed_count']} variants fixed. "
        f"Distribution: {certs['counts_after_cleaning']}"
    )
    print(
        f"Orphan where-to-watch rows: {counts['orphan_where_to_watch']} | "
        f"Aliases: {counts['title_aliases_total']}"
    )
    print(f"Wrote SQLite DB -> {DEFAULT_DB_PATH}")
    print(f"Wrote JSON files -> {DEFAULT_CLEAN_DIR}")


if __name__ == "__main__":
    main()
