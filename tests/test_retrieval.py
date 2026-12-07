"""Phase 4 tests: hybrid retrieval, all 6 local tools, certificate safety, and gold eval."""

from __future__ import annotations

from app.tools import (
    compare_titles,
    find_similar,
    plan_movie_night,
    relax_filters,
    search_titles,
    where_to_watch,
)
from scripts.eval_retrieval import evaluate


def test_search_titles_hybrid_and_hydration() -> None:
    """Verify search_titles returns <= 5 hydrated picks with matched_signals."""
    res = search_titles("college friendship comedy")
    picks = res["picks"]
    assert 1 <= len(picks) <= 5
    for p in picks:
        assert p["title_id"]
        assert p["tmdb_url"]
        assert isinstance(p["where_to_watch"], list) and len(p["where_to_watch"]) >= 1
        assert "matched_signals" in p
        if p["rating"] is None:
            assert p["rating_label"] == "not rated"


def test_certificate_safety_unknown_handling() -> None:
    """Family-safe excludes A and Unknown; other queries tag Unknown with note."""
    fam = search_titles("family comedy movie")
    assert len(fam["picks"]) >= 1
    for p in fam["picks"]:
        assert p["certification_in"] not in ("A", "Unknown")

    kannada = search_titles("Kannada thriller")
    unknowns = [p for p in kannada["picks"] if p["certification_in"] == "Unknown"]
    for p in unknowns:
        assert p["certificate_note"] == "certificate unknown"


def test_find_similar_in_and_out_of_dataset() -> None:
    """find_similar resolves dataset aliases and refuses outside titles."""
    hit = find_similar("Iron Man")
    assert hit["in_dataset"] is True
    assert len(hit["picks"]) >= 1
    assert all(p["title_id"] != hit["seed_title_id"] for p in hit["picks"])

    miss = find_similar("NonExistentMovieXYZ99")
    assert miss["in_dataset"] is False
    assert miss["picks"] == []


def test_where_to_watch_and_compare_titles() -> None:
    """where_to_watch and compare_titles return exact catalog.db rows."""
    wtw = where_to_watch("m_1726")
    assert wtw["found"] is True
    assert len(wtw["options"]) >= 1
    assert all(opt["region"] == "IN" and opt["as_of"] == "2026-11-21" for opt in wtw["options"])

    cmp_res = compare_titles(["m_1726", "m_299534"])
    assert len(cmp_res["items"]) == 2


def test_plan_movie_night_and_relax_filters() -> None:
    """plan_movie_night respects time_budget; relax_filters suggests valid relaxations."""
    plan = plan_movie_night(group="friends", mood="funny", time_budget=260)
    assert plan["main"] is not None
    assert plan["total_runtime_min"] <= 260

    relaxed = relax_filters(
        {"language": "Kannada", "type": "Series", "free_to_watch": True, "platform": "netflix", "era": "1990s"},
        query="sci-fi",
    )
    assert len(relaxed) >= 1
    assert all(r["matching_count"] > 0 for r in relaxed)


def test_gold_queries_zero_filter_violations() -> None:
    """Gold set must have 0 filter violations and strong Hit@5."""
    metrics = evaluate()
    assert metrics["filter_violations"] == 0
    assert metrics["hit_at_5"] >= 0.85
