"""Phase 5 tests: deterministic fast-path parser for simple queries and voice/chip commands."""

from __future__ import annotations

from app.parser import parse_fast_path
from app.schemas import SessionContext


def test_fast_path_voice_and_chip_commands() -> None:
    """Verify voice/chip commands resolve deterministically with session context."""
    ctx = SessionContext(
        last_query="Hindi comedy movie",
        last_filters={"language": "Hindi", "type": "Movie"},
        last_picks=[
            {"title_id": "m_456570", "title": "Hindi Medium"},
            {"title_id": "m_1726", "title": "Iron Man"},
            {"title_id": "m_299534", "title": "Avengers: Endgame"},
        ],
    )

    nxt = parse_fast_path("next", ctx)
    assert nxt is not None and nxt.tool_name == "search_titles"
    assert "m_456570" in nxt.args["exclude_ids"]

    free_cmd = parse_fast_path("only free ones", ctx)
    assert free_cmd is not None and free_cmd.args["filters"]["free_to_watch"] is True

    shorter_cmd = parse_fast_path("shorter", ctx)
    assert shorter_cmd is not None and shorter_cmd.args["filters"]["max_runtime_min"] == 110

    sim_cmd = parse_fast_path("more like the second one", ctx)
    assert sim_cmd is not None and sim_cmd.tool_name == "find_similar"
    assert sim_cmd.args["title"] == "Iron Man"

    cmp_cmd = parse_fast_path("compare first and third", ctx)
    assert cmp_cmd is not None and cmp_cmd.tool_name == "compare_titles"
    assert cmp_cmd.args["ids"] == ["m_456570", "m_299534"]

    read_cmd = parse_fast_path("read it out", ctx)
    assert read_cmd is not None and read_cmd.read_only_spoken is True

    plan_cmd = parse_fast_path("plan my night", ctx)
    assert plan_cmd is not None and plan_cmd.tool_name == "plan_movie_night"


def test_complex_or_negated_query_skips_fast_path() -> None:
    """Complex or negated queries return None so the Groq planner handles them."""
    ctx = SessionContext()
    assert parse_fast_path("something light about friendship, Kannada or Hindi, under 2 hours, free to watch", ctx) is None
    assert parse_fast_path("comedy movie not on Netflix", ctx) is None
