"""Phase 4: Local, dataset-only retrieval and recommendation tools.

Zero network calls and zero LLM calls. Reads only from storage/catalog.db
(SQLite + FTS5) and the local ChromaDB vector index via a single thin
vector-store adapter so the backend can be swapped without touching callers.
"""

from __future__ import annotations

import math
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings
from dotenv import load_dotenv

from app.embeddings import COLLECTION_NAME, embed_query, get_chroma_dir

load_dotenv()

ROOT_DIR = Path(__file__).resolve().parent.parent

# Named tunable ranking weights (tuned in Phase 4 eval)
RANKING_WEIGHTS: dict[str, float] = {
    "fused": 0.70,
    "rating": 0.20,
    "popularity": 0.10,
}
RRF_K = 60
MMR_LAMBDA = 0.75

# Singletons for local DB & Chroma collection
_chroma_collection = None
_bayesian_stats: tuple[float, float] | None = None


def _get_db_path() -> Path:
    env_path = os.getenv("LOOKUP_PATH", "data/catalog.db").strip()
    p = Path(env_path)
    return p if p.is_absolute() else ROOT_DIR / p


def ensure_catalog_ready() -> Path:
    """Ensure the SQLite catalog exists and has the titles table populated."""
    db_path = _get_db_path()
    needs_build = not db_path.exists()
    if not needs_build:
        conn = sqlite3.connect(db_path)
        try:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='titles'"
            ).fetchone()
            needs_build = row is None
        finally:
            conn.close()

    if needs_build:
        from scripts.ingest_data import run_ingestion

        run_ingestion(db_path=db_path)
    return db_path


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(_get_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def _get_collection():
    global _chroma_collection
    if _chroma_collection is None:
        client = chromadb.PersistentClient(
            path=str(get_chroma_dir()),
            settings=Settings(anonymized_telemetry=False),
        )
        _chroma_collection = client.get_collection(COLLECTION_NAME)
    return _chroma_collection


def _get_bayesian_constants() -> tuple[float, float]:
    """Return (C=mean rating, m=25th percentile vote_count) from catalog.db."""
    global _bayesian_stats
    if _bayesian_stats is not None:
        return _bayesian_stats
    conn = _get_conn()
    try:
        c_row = conn.execute(
            "SELECT AVG(rating) AS c_val FROM titles WHERE rating IS NOT NULL"
        ).fetchone()
        c_val = float(c_row["c_val"]) if c_row and c_row["c_val"] is not None else 6.5
        votes = [
            r[0]
            for r in conn.execute(
                "SELECT vote_count FROM titles ORDER BY vote_count ASC"
            ).fetchall()
        ]
        m_val = float(votes[len(votes) // 4]) if votes else 100.0
    finally:
        conn.close()
    _bayesian_stats = (c_val, m_val)
    return _bayesian_stats


# ---------------------------------------------------------------------------
# Thin Vector Store Adapter (swappable backend)
# ---------------------------------------------------------------------------

def search_vectors(
    query_vec: list[float],
    where: dict[str, Any] | None = None,
    top_k: int = 50,
) -> list[dict[str, Any]]:
    """Query the active vector store and return normalized candidate dicts."""
    col = _get_collection()
    total = col.count()
    n_results = min(max(top_k, 1), total) if total > 0 else 1
    kwargs: dict[str, Any] = {
        "query_embeddings": [query_vec],
        "n_results": n_results,
        "include": ["metadatas", "distances", "embeddings"],
    }
    if where:
        kwargs["where"] = where

    res = col.query(**kwargs)
    ids = res.get("ids", [[]])[0]
    dists = res.get("distances", [[]])[0]
    metas = res.get("metadatas", [[]])[0]
    embs = res.get("embeddings", [[]])[0]

    out: list[dict[str, Any]] = []
    for tid, dist, meta, emb in zip(ids, dists, metas, embs):
        out.append(
            {
                "title_id": tid,
                "distance": float(dist),
                "embedding": [float(x) for x in emb],
                "metadata": meta,
            }
        )
    return out


def get_stored_embedding(title_id: str) -> list[float] | None:
    """Fetch a stored embedding vector by title_id from the vector store."""
    col = _get_collection()
    res = col.get(ids=[title_id], include=["embeddings"])
    embs = res.get("embeddings")
    if embs is None or len(embs) == 0:
        return None
    return [float(x) for x in embs[0]]


# ---------------------------------------------------------------------------
# Deterministic Query Understanding (Rule-Based Filter Extraction)
# ---------------------------------------------------------------------------

_LANGUAGE_MAP = {
    "english": "English",
    "hollywood": "English",
    "hindi": "Hindi",
    "bollywood": "Hindi",
    "tamil": "Tamil",
    "kollywood": "Tamil",
    "telugu": "Telugu",
    "tollywood": "Telugu",
    "malayalam": "Malayalam",
    "mollywood": "Malayalam",
    "kannada": "Kannada",
    "sandalwood": "Kannada",
    "korean": "Korean",
    "kdrama": "Korean",
    "k-drama": "Korean",
    "japanese": "Japanese",
    "anime": "Japanese",
    "spanish": "Spanish",
    "french": "French",
}

_PLATFORM_MAP = {
    "netflix": "netflix",
    "amazon prime video": "amazon prime video",
    "prime video": "amazon prime video",
    "prime": "amazon prime video",
    "jiohotstar": "jiohotstar",
    "hotstar": "jiohotstar",
    "jio hotstar": "jiohotstar",
    "zee5": "zee5",
    "sonyliv": "sonyliv",
    "sony liv": "sonyliv",
    "youtube": "youtube",
    "apple tv": "apple tv",
    "mx player": "mx player",
    "sun nxt": "sun nxt",
    "aha": "aha",
    "mubi": "mubi",
    "crunchyroll": "crunchyroll",
    "lionsgate": "lionsgate play",
}

_AVOID_MAP = {
    "gore": "gore",
    "violence": "violence",
    "violent": "violence",
    "sexual": "sexual content",
    "nudity": "sexual content",
    "drugs": "drugs",
    "suicide": "suicide or self harm",
    "self harm": "suicide or self harm",
    "self-harm": "suicide or self harm",
    "strong language": "strong language",
    "adults only": "adults only (a)",
}


def normalize_alias(text: str | None) -> str:
    """Lowercase, punctuation-stripped normalization matching Phase 1 aliases."""
    if not text:
        return ""
    cleaned = "".join(ch if (ch.isalnum() or ch.isspace()) else " " for ch in text.lower())
    return " ".join(cleaned.split())


def resolve_title_alias(title: str) -> str | None:
    """Resolve a title string strictly against catalog.db title_aliases."""
    norm = normalize_alias(title)
    if not norm:
        return None
    conn = _get_conn()
    try:
        row = conn.execute(
            "SELECT title_id FROM title_aliases WHERE alias = ?", (norm,)
        ).fetchone()
        return row["title_id"] if row else None
    finally:
        conn.close()


def parse_query_filters(query: str) -> dict[str, Any]:
    """Deterministically extract structured filters from natural-language / Hinglish / Kannada-English queries."""
    q_low = f" {query.lower()} "
    filters: dict[str, Any] = {}

    # Language / industry
    for kw, lang in _LANGUAGE_MAP.items():
        if re.search(rf"\b{re.escape(kw)}\b", q_low):
            filters["language"] = lang
            break

    # Type (Movie / Series)
    if re.search(r"\b(series|web series|show|shows|kdrama|k-drama|episodes|season)\b", q_low):
        filters["type"] = "Series"
    elif re.search(r"\b(movie|movies|film|films|cinema)\b", q_low):
        filters["type"] = "Movie"

    # Era / release year
    era_m = re.search(r"\b(19[3-9]0s|20[0-2]0s)\b", q_low)
    if era_m:
        filters["era"] = era_m.group(1)
    elif re.search(r"\b(recent|latest|new)\b", q_low):
        filters["era"] = "2020s"

    # Runtime
    under_min = re.search(r"\b(?:under|below|less than|within)\s+(\d{2,3})\s*(?:min|mins|minutes)\b", q_low)
    under_hr = re.search(r"\b(?:under|below|less than|within)\s+(\d(?:\.\d)?)\s*(?:hr|hrs|hour|hours)\b", q_low)
    if under_min:
        filters["max_runtime_min"] = int(under_min.group(1))
    elif under_hr:
        filters["max_runtime_min"] = int(float(under_hr.group(1)) * 60)
    elif re.search(r"\b(short|quick|chota|kam time)\b", q_low):
        filters["max_runtime_min"] = 110

    # Platform
    for kw, pg in _PLATFORM_MAP.items():
        if re.search(rf"\b{re.escape(kw)}\b", q_low):
            filters["platform"] = pg
            break

    # Free to watch
    if re.search(r"\b(free|free to watch|free-to-watch|without subscription|muft)\b", q_low):
        filters["free_to_watch"] = True

    # Family / Kids safety & certificates
    if re.search(r"\b(family|kids|children|parivaar|family jote|with family)\b", q_low):
        filters["family_safe"] = True
        if "family" in q_low or "parivaar" in q_low:
            filters["watch_with"] = "family"
    elif re.search(r"\b(friends|doston|friends ke saath|college friends)\b", q_low):
        filters["watch_with"] = "friends"
    elif re.search(r"\b(date|girlfriend|boyfriend|romantic night)\b", q_low):
        filters["watch_with"] = "date"
    elif re.search(r"\b(alone|solo|by myself)\b", q_low):
        filters["watch_with"] = "alone"

    # Explicit certificate
    if re.search(r"\bcert(?:ificate)?\s+u\b|\bu-rated\b", q_low):
        filters["certification_in"] = "U"
    elif re.search(r"\bcert(?:ificate)?\s+ua\b|\bu/a\b", q_low):
        filters["certification_in"] = "UA"

    # Intensity (including Hinglish)
    if re.search(r"\b(light|lighthearted|light-hearted|chill|halka|timepass|feel good|feel-good)\b", q_low):
        filters["intensity"] = "Light"
    elif re.search(r"\b(heavy|intense|dark|gritty|brutal)\b", q_low):
        filters["intensity"] = "Heavy"

    # Avoid content_notes
    avoid: list[str] = []
    if re.search(r"\b(no|avoid|without)\b", q_low):
        for kw, note in _AVOID_MAP.items():
            if re.search(rf"\b(?:no|avoid|without)\s+(?:\w+\s+)?{re.escape(kw)}\b", q_low):
                if note not in avoid:
                    avoid.append(note)
    if avoid:
        filters["avoid_content"] = avoid

    # "more like <title>" detection
    like_m = re.search(r"(?:more like|similar to|like)\s+[\"']?([^\"',.?!]+)[\"']?", query, re.IGNORECASE)
    if like_m:
        candidate = like_m.group(1).strip()
        tid = resolve_title_alias(candidate)
        if tid:
            filters["similar_to_id"] = tid
            filters["similar_to_query"] = candidate

    return filters


# ---------------------------------------------------------------------------
# Hard Filtering, FTS5 Keyword Search, RRF, Quality Re-Rank, MMR & Hydration
# ---------------------------------------------------------------------------

def _build_chroma_where(filters: dict[str, Any]) -> dict[str, Any] | None:
    """Build ChromaDB scalar `where` clause from filters."""
    clauses: list[dict[str, Any]] = []

    if filters.get("type"):
        clauses.append({"type": {"$eq": filters["type"]}})
    if filters.get("language"):
        clauses.append({"language": {"$eq": filters["language"]}})
    if filters.get("era"):
        clauses.append({"era": {"$eq": filters["era"]}})
    if filters.get("free_to_watch") is True:
        clauses.append({"free_to_watch": {"$eq": True}})
    if filters.get("intensity"):
        clauses.append({"intensity": {"$eq": filters["intensity"]}})
    if filters.get("certification_in"):
        clauses.append({"certification_in": {"$eq": filters["certification_in"]}})
    if filters.get("family_safe"):
        clauses.append({"certification_in": {"$nin": ["A", "Unknown"]}})
    if filters.get("max_runtime_min") is not None:
        clauses.append({"runtime_min": {"$gt": 0}})
        clauses.append({"runtime_min": {"$lte": int(filters["max_runtime_min"])}})

    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def _passes_python_filters(meta: dict[str, Any], filters: dict[str, Any]) -> bool:
    """Apply exact scalar + delimited-string filters in Python."""
    if filters.get("type") and meta.get("type") != filters["type"]:
        return False
    if filters.get("language") and meta.get("language") != filters["language"]:
        return False
    if filters.get("era") and meta.get("era") != filters["era"]:
        return False
    if filters.get("free_to_watch") is True and meta.get("free_to_watch") is not True:
        return False
    if filters.get("intensity") and meta.get("intensity") != filters["intensity"]:
        return False
    if filters.get("certification_in") and meta.get("certification_in") != filters["certification_in"]:
        return False
    if filters.get("family_safe"):
        if meta.get("certification_in") in ("A", "Unknown"):
            return False
        if meta.get("content_notes"):
            return False
    if filters.get("max_runtime_min") is not None:
        rt = meta.get("runtime_min", -1)
        if rt <= 0 or rt > int(filters["max_runtime_min"]):
            return False

    if filters.get("platform"):
        pg = filters["platform"].strip().lower()
        if f"|{pg}|" not in (meta.get("platform_groups") or ""):
            return False
    if filters.get("watch_with"):
        ww = filters["watch_with"].strip().lower()
        ww_str = meta.get("watch_with") or ""
        if f"|{ww}|" not in ww_str and "|anyone|" not in ww_str:
            return False
    if filters.get("mood"):
        md = filters["mood"].strip().lower()
        if f"|{md}|" not in (meta.get("mood") or ""):
            return False
    if filters.get("avoid_content"):
        cn = meta.get("content_notes") or ""
        for note in filters["avoid_content"]:
            if f"|{note.strip().lower()}|" in cn:
                return False
    return True


def _fts5_search(query: str, limit: int = 50) -> list[str]:
    """Run SQLite FTS5 BM25 keyword search over title, keywords, genres, overview."""
    tokens = [t for t in re.findall(r"[a-zA-Z0-9]+", query.lower()) if len(t) >= 2]
    if not tokens:
        return []
    fts_expr = " OR ".join(f'"{t}"' for t in tokens[:12])
    conn = _get_conn()
    try:
        rows = conn.execute(
            """
            SELECT title_id
            FROM titles_fts
            WHERE titles_fts MATCH ?
            ORDER BY bm25(titles_fts) ASC
            LIMIT ?
            """,
            (fts_expr, limit),
        ).fetchall()
        return [r["title_id"] for r in rows]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def _load_metadata_map(title_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch Chroma metadata + embeddings for FTS5-only candidates if needed."""
    if not title_ids:
        return {}
    col = _get_collection()
    res = col.get(ids=title_ids, include=["metadatas", "embeddings"])
    out: dict[str, dict[str, Any]] = {}
    for tid, meta, emb in zip(
        res.get("ids", []), res.get("metadatas", []), res.get("embeddings", [])
    ):
        out[tid] = {
            "title_id": tid,
            "metadata": meta,
            "embedding": [float(x) for x in emb],
        }
    return out


def _cosine_sim(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _mmr_select(
    ranked_items: list[dict[str, Any]],
    k: int = 5,
    lambda_mult: float = MMR_LAMBDA,
) -> list[dict[str, Any]]:
    """Select up to k diverse items using Maximal Marginal Relevance."""
    if len(ranked_items) <= k:
        return ranked_items
    selected: list[dict[str, Any]] = [ranked_items[0]]
    remaining = ranked_items[1:]
    while remaining and len(selected) < k:
        best_idx = 0
        best_mmr = -1e9
        for idx, cand in enumerate(remaining):
            rel = cand["final_score"]
            max_sim = max(
                _cosine_sim(cand["embedding"], sel["embedding"])
                for sel in selected
            )
            mmr = lambda_mult * rel - (1.0 - lambda_mult) * max_sim
            if mmr > best_mmr:
                best_mmr = mmr
                best_idx = idx
        selected.append(remaining.pop(best_idx))
    return selected


def _hydrate_picks(
    selected: list[dict[str, Any]],
    filters: dict[str, Any],
    query: str,
) -> list[dict[str, Any]]:
    """Hydrate picks strictly from storage/catalog.db (never Chroma metadata)."""
    if not selected:
        return []
    ids = [item["title_id"] for item in selected]
    placeholders = ", ".join(["?"] * len(ids))
    conn = _get_conn()
    try:
        rows = {
            r["title_id"]: dict(r)
            for r in conn.execute(
                f"SELECT * FROM titles WHERE title_id IN ({placeholders})", ids
            ).fetchall()
        }
        wtw_map: dict[str, list[dict[str, Any]]] = {tid: [] for tid in ids}
        for r in conn.execute(
            f"""
            SELECT platform_group, access_type, region, as_of, title_id
            FROM where_to_watch
            WHERE title_id IN ({placeholders})
            """,
            ids,
        ).fetchall():
            wtw_map[r["title_id"]].append(
                {
                    "platform_group": r["platform_group"],
                    "access_type": r["access_type"],
                    "region": r["region"],
                    "as_of": r["as_of"],
                }
            )
    finally:
        conn.close()

    q_tokens = set(re.findall(r"[a-zA-Z0-9]+", query.lower()))
    hydrated: list[dict[str, Any]] = []
    for item in selected:
        tid = item["title_id"]
        row = rows.get(tid)
        if not row:
            continue

        raw_rating = row.get("rating")
        rating_val = float(raw_rating) if raw_rating is not None and raw_rating >= 0 else None
        rating_label = f"{rating_val:.1f}/10" if rating_val is not None else "not rated"

        cert = row.get("certification_in") or "Unknown"
        cert_note = "certificate unknown" if cert == "Unknown" else None

        kw_list = [k.strip() for k in (row.get("keywords") or "").split(",") if k.strip()]
        matched_kws = [k for k in kw_list if any(tok in k.lower() for tok in q_tokens)][:5]

        pick: dict[str, Any] = {
            "title_id": tid,
            "title": row["title"],
            "type": row["type"],
            "release_year": row["release_year"],
            "language": row["language"],
            "runtime_min": row.get("runtime_min"),
            "seasons": row.get("seasons") if row["type"] == "Series" else None,
            "rating": rating_val,
            "rating_label": rating_label,
            "certification_in": cert,
            "certificate_note": cert_note,
            "hook": row.get("hook"),
            "overview": row.get("overview"),
            "tmdb_url": row.get("tmdb_url"),
            "poster_url": row.get("poster_url"),
            "watch_page_url": row.get("watch_page_url"),
            "where_to_watch": wtw_map.get(tid, []),
            "matched_signals": {
                "mood": [m.strip() for m in (row.get("mood") or "").split(",") if m.strip()],
                "themes": [t.strip() for t in (row.get("themes") or "").split(",") if t.strip()],
                "keywords": matched_kws,
                "filters": {k: v for k, v in filters.items() if v is not None},
            },
            "score": round(item.get("final_score", 0.0), 4),
        }
        hydrated.append(pick)
    return hydrated


# ---------------------------------------------------------------------------
# The 6 Local Dataset-Only Tools
# ---------------------------------------------------------------------------

def search_titles(
    query: str,
    filters: dict[str, Any] | None = None,
    limit: int = 5,
    exclude_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Hybrid dense + FTS5 BM25 search with RRF, Bayesian re-rank, and MMR diversity."""
    merged_filters = parse_query_filters(query)
    if filters:
        merged_filters.update({k: v for k, v in filters.items() if v is not None})

    q_vec = embed_query(query)
    where_clause = _build_chroma_where(merged_filters)
    exclude = exclude_ids or set()

    # 1. Dense candidates (widen automatically if < 5 survive Python filters)
    dense_filtered: list[dict[str, Any]] = []
    for pool_k in (50, 150, 3000):
        raw_dense = search_vectors(q_vec, where=where_clause, top_k=pool_k)
        dense_filtered = [
            c
            for c in raw_dense
            if c["title_id"] not in exclude
            and _passes_python_filters(c["metadata"], merged_filters)
        ]
        if len(dense_filtered) >= limit or pool_k == 3000:
            break

    # 2. FTS5 keyword candidates + Python filter alignment
    fts_ids = [tid for tid in _fts5_search(query, limit=50) if tid not in exclude]
    dense_by_id = {c["title_id"]: c for c in dense_filtered}
    missing_for_fts = [tid for tid in fts_ids if tid not in dense_by_id]
    fts_extra = _load_metadata_map(missing_for_fts)

    fts_filtered_ids: list[str] = []
    for tid in fts_ids:
        cand = dense_by_id.get(tid) or fts_extra.get(tid)
        if cand and _passes_python_filters(cand["metadata"], merged_filters):
            fts_filtered_ids.append(tid)
            if tid not in dense_by_id:
                dense_by_id[tid] = cand

    # 3. Reciprocal Rank Fusion (k = 60)
    rrf_scores: dict[str, float] = {}
    for rank, cand in enumerate(dense_filtered, start=1):
        tid = cand["title_id"]
        rrf_scores[tid] = rrf_scores.get(tid, 0.0) + 1.0 / (RRF_K + rank)
    for rank, tid in enumerate(fts_filtered_ids, start=1):
        rrf_scores[tid] = rrf_scores.get(tid, 0.0) + 1.0 / (RRF_K + rank)

    if not rrf_scores:
        return {
            "picks": [],
            "filters_applied": merged_filters,
            "relax_suggestions": relax_filters(merged_filters, query=query),
        }

    # 4. Bayesian rating + log-scaled popularity re-rank
    max_rrf = max(rrf_scores.values()) or 1.0
    c_mean, m_votes = _get_bayesian_constants()

    scored: list[dict[str, Any]] = []
    for tid, rrf_val in rrf_scores.items():
        cand = dense_by_id[tid]
        meta = cand["metadata"]

        norm_fused = rrf_val / max_rrf
        raw_r = float(meta.get("rating", -1.0))
        votes = float(meta.get("vote_count", 0))
        if raw_r < 0:
            norm_rating = 0.0
        else:
            bayes_r = (votes / (votes + m_votes)) * raw_r + (m_votes / (votes + m_votes)) * c_mean
            norm_rating = min(max(bayes_r / 10.0, 0.0), 1.0)

        pop = max(float(meta.get("popularity", 0.0)), 0.0)
        norm_pop = min(math.log1p(pop) / math.log1p(2500.0), 1.0)

        final_score = (
            RANKING_WEIGHTS["fused"] * norm_fused
            + RANKING_WEIGHTS["rating"] * norm_rating
            + RANKING_WEIGHTS["popularity"] * norm_pop
        )
        scored.append(
            {
                "title_id": tid,
                "embedding": cand["embedding"],
                "metadata": meta,
                "final_score": final_score,
            }
        )

    scored.sort(key=lambda x: x["final_score"], reverse=True)
    selected = _mmr_select(scored, k=limit, lambda_mult=MMR_LAMBDA)
    picks = _hydrate_picks(selected, merged_filters, query)
    return {
        "picks": picks,
        "filters_applied": merged_filters,
        "relax_suggestions": [],
    }


def find_similar(
    title: str,
    filters: dict[str, Any] | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Find similar titles strictly if `title` exists in catalog.db."""
    seed_id = resolve_title_alias(title)
    if not seed_id:
        return {
            "in_dataset": False,
            "seed_title": title,
            "picks": [],
        }

    seed_vec = get_stored_embedding(seed_id)
    if seed_vec is None:
        return {"in_dataset": False, "seed_title": title, "picks": []}

    active_filters = dict(filters) if filters else {}
    where_clause = _build_chroma_where(active_filters)

    candidates: list[dict[str, Any]] = []
    for pool_k in (50, 150, 3000):
        raw = search_vectors(seed_vec, where=where_clause, top_k=pool_k)
        candidates = [
            c
            for c in raw
            if c["title_id"] != seed_id
            and _passes_python_filters(c["metadata"], active_filters)
        ]
        if len(candidates) >= limit or pool_k == 3000:
            break

    for c in candidates:
        c["final_score"] = max(1.0 - c["distance"], 0.0)
    selected = _mmr_select(candidates, k=limit, lambda_mult=MMR_LAMBDA)
    picks = _hydrate_picks(selected, active_filters, title)
    return {
        "in_dataset": True,
        "seed_title_id": seed_id,
        "picks": picks,
    }


def lookup_title(title_query: str) -> dict[str, Any]:
    """Look up a specific movie/series by exact alias or case-insensitive SQL title match."""
    tid = resolve_title_alias(title_query)
    if not tid:
        q_clean = title_query.strip()
        if q_clean:
            conn = _get_conn()
            try:
                row = conn.execute(
                    """
                    SELECT title_id FROM titles
                    WHERE LOWER(title) = LOWER(?) OR LOWER(original_title) = LOWER(?)
                    ORDER BY vote_count DESC LIMIT 1
                    """,
                    (q_clean, q_clean),
                ).fetchone()
                if not row:
                    row = conn.execute(
                        """
                        SELECT title_id FROM titles
                        WHERE LOWER(title) LIKE LOWER(?)
                        ORDER BY vote_count DESC LIMIT 1
                        """,
                        (f"%{q_clean}%",),
                    ).fetchone()
                if row:
                    tid = row["title_id"]
            finally:
                conn.close()

    if not tid:
        similar = search_titles(title_query, limit=3)
        return {
            "found": False,
            "title_query": title_query,
            "picks": similar.get("picks", []),
        }

    picks = _hydrate_picks([{"title_id": tid, "final_score": 1.0}], {}, title_query)
    conn = _get_conn()
    genres_str = ""
    try:
        g_row = conn.execute("SELECT genres FROM titles WHERE title_id = ?", (tid,)).fetchone()
        if g_row and g_row["genres"]:
            genres_str = g_row["genres"]
    finally:
        conn.close()

    if picks:
        picks[0]["matched_signals"]["genres"] = [g.strip() for g in genres_str.split(",") if g.strip()]
    return {
        "found": True,
        "title_query": title_query,
        "genres": genres_str,
        "picks": picks,
    }


def where_to_watch(title_id: str) -> dict[str, Any]:
    """Return exact Indian streaming availability rows from catalog.db."""
    conn = _get_conn()
    try:
        title_row = conn.execute(
            "SELECT title_id, title, watch_page_url FROM titles WHERE title_id = ?",
            (title_id,),
        ).fetchone()
        if not title_row:
            return {"found": False, "title_id": title_id, "options": []}
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT platform_group, access_type, region, as_of
                FROM where_to_watch
                WHERE title_id = ?
                """,
                (title_id,),
            ).fetchall()
        ]
    finally:
        conn.close()

    return {
        "found": True,
        "title_id": title_row["title_id"],
        "title": title_row["title"],
        "watch_page_url": title_row["watch_page_url"],
        "options": rows,
    }


def compare_titles(ids: list[str]) -> dict[str, Any]:
    """Return side-by-side dataset fields for 2 to 3 title_ids."""
    unique_ids = list(dict.fromkeys(ids))[:3]
    if len(unique_ids) < 2:
        return {"error": "Provide 2 to 3 valid title_ids to compare.", "items": []}

    fake_selected = [{"title_id": tid, "final_score": 1.0} for tid in unique_ids]
    items = _hydrate_picks(fake_selected, {}, "")
    return {"items": items}


def plan_movie_night(
    group: str,
    mood: str,
    time_budget: int,
    platform_limits: list[str] | None = None,
) -> dict[str, Any]:
    """Pick 1 main feature + 1 short backup whose combined runtime_min fits time_budget."""
    filters: dict[str, Any] = {
        "type": "Movie",
        "watch_with": group.lower(),
        "max_runtime_min": time_budget,
    }
    if group.lower() == "family":
        filters["family_safe"] = True

    res = search_titles(f"{mood} movie for {group}", filters=filters, limit=15)
    candidates = res["picks"]

    if platform_limits:
        allowed = {p.strip().lower() for p in platform_limits}
        candidates = [
            c
            for c in candidates
            if any(w["platform_group"].lower() in allowed for w in c["where_to_watch"])
        ]

    skipped_missing_runtime: list[str] = []
    valid: list[dict[str, Any]] = []
    for c in candidates:
        rt = c.get("runtime_min")
        if rt is None or rt <= 0:
            skipped_missing_runtime.append(c["title_id"])
        else:
            valid.append(c)

    if not valid:
        return {
            "main": None,
            "backup": None,
            "total_runtime_min": 0,
            "time_budget": time_budget,
            "skipped_missing_runtime": skipped_missing_runtime,
            "note": "No movies with known runtime fit within the time budget.",
        }

    main_pick = valid[0]
    remaining_min = time_budget - int(main_pick["runtime_min"])
    backup_pick = next(
        (c for c in valid[1:] if int(c["runtime_min"]) <= remaining_min),
        None,
    )
    total_rt = int(main_pick["runtime_min"]) + (
        int(backup_pick["runtime_min"]) if backup_pick else 0
    )
    note = (
        f"Skipped {len(skipped_missing_runtime)} title(s) with missing runtime."
        if skipped_missing_runtime
        else None
    )
    return {
        "main": main_pick,
        "backup": backup_pick,
        "total_runtime_min": total_rt,
        "time_budget": time_budget,
        "skipped_missing_runtime": skipped_missing_runtime,
        "note": note,
    }


def relax_filters(
    filters: dict[str, Any],
    query: str = "",
) -> list[dict[str, Any]]:
    """Loosen ONE constraint at a time in smallest-change order and report match counts."""
    relax_order = [
        "platform",
        "free_to_watch",
        "max_runtime_min",
        "era",
        "language",
        "intensity",
        "watch_with",
    ]
    suggestions: list[dict[str, Any]] = []
    for key in relax_order:
        if key not in filters or filters[key] is None:
            continue
        relaxed = {k: v for k, v in filters.items() if k != key}
        where_clause = _build_chroma_where(relaxed)
        q_vec = embed_query(query or "popular movie")
        raw = search_vectors(q_vec, where=where_clause, top_k=3000)
        count = sum(1 for c in raw if _passes_python_filters(c["metadata"], relaxed))
        if count > 0:
            suggestions.append(
                {
                    "relaxed_filter": key,
                    "removed_value": filters[key],
                    "matching_count": count,
                }
            )
    return suggestions
