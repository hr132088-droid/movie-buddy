"""Deterministic fast-path parser for simple requests and voice/chip commands."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.schemas import SessionContext
from app.tools import parse_query_filters, resolve_title_alias

_ORDINALS = {
    "first": 0,
    "1st": 0,
    "#1": 0,
    "second": 1,
    "2nd": 1,
    "#2": 1,
    "third": 2,
    "3rd": 2,
    "#3": 2,
    "fourth": 3,
    "4th": 3,
    "#4": 3,
    "fifth": 4,
    "5th": 4,
    "#5": 4,
}


@dataclass
class ParsedAction:
    """Structured action produced by the fast-path parser."""

    tool_name: str
    args: dict[str, Any]
    preferred_layout: str | None = None
    read_only_spoken: bool = False


def _extract_ordinals(text: str) -> list[int]:
    found: list[int] = []
    for word, idx in _ORDINALS.items():
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text.lower()):
            if idx not in found:
                found.append(idx)
    return found


def parse_fast_path(message: str, context: SessionContext) -> ParsedAction | None:
    """Return a ParsedAction if message can skip Groq Call 1 (planner), else None."""
    msg = message.strip()
    low = msg.lower()
    last_picks = context.last_picks or []
    last_filters = dict(context.last_filters or {})

    # 1. "read it out" -> repeat spoken summary from last picks without LLM
    if re.search(r"\b(read it out|read aloud|speak it)\b", low) and last_picks:
        return ParsedAction(
            tool_name="read_out",
            args={"picks": last_picks},
            preferred_layout="PickCards",
            read_only_spoken=True,
        )

    # 2. "next" / "more" -> paginate using last_query & last_filters, excluding seen IDs
    if low in ("next", "more", "show more", "next ones") and context.last_query:
        seen = {p["title_id"] for p in last_picks if p.get("title_id")}
        return ParsedAction(
            tool_name="search_titles",
            args={
                "query": context.last_query,
                "filters": last_filters,
                "exclude_ids": list(seen),
            },
        )

    # 3. "only free ones" / "free only" / "shorter" / "hindi only" chip taps
    if low in ("only free ones", "free only"):
        last_filters["free_to_watch"] = True
        return ParsedAction(
            tool_name="search_titles",
            args={"query": context.last_query or "popular movie", "filters": last_filters},
        )

    if low == "shorter":
        last_filters["max_runtime_min"] = 110
        return ParsedAction(
            tool_name="search_titles",
            args={"query": context.last_query or "popular movie", "filters": last_filters},
        )

    # 4. "more like the second one" / "more like #2"
    if "more like" in low:
        ords = _extract_ordinals(low)
        if ords and last_picks and ords[0] < len(last_picks):
            seed_title = last_picks[ords[0]].get("title", "")
            if seed_title:
                return ParsedAction(
                    tool_name="find_similar",
                    args={"title": seed_title, "filters": {}},
                )
        # Direct "more like <dataset title>"
        like_m = re.search(r"more like\s+[\"']?([^\"',.?!]+)[\"']?", msg, re.IGNORECASE)
        if like_m:
            candidate = like_m.group(1).strip()
            if resolve_title_alias(candidate):
                return ParsedAction(
                    tool_name="find_similar",
                    args={"title": candidate, "filters": {}},
                )

    # 5. "compare first and third"
    if "compare" in low and last_picks:
        ords = _extract_ordinals(low)
        ids = [last_picks[i]["title_id"] for i in ords if i < len(last_picks)]
        if len(ids) >= 2:
            return ParsedAction(
                tool_name="compare_titles",
                args={"ids": ids[:3]},
                preferred_layout="CompareView",
            )

    # 6. "plan my night"
    if re.search(r"\bplan my night\b", low):
        group = last_filters.get("watch_with", "friends")
        mood = "funny"
        budget = last_filters.get("max_runtime_min", 210)
        return ParsedAction(
            tool_name="plan_movie_night",
            args={"group": group, "mood": mood, "time_budget": budget},
            preferred_layout="MovieNightPlan",
        )

    # 7. Platform shelf request ("what's on Netflix / Prime / JioHotstar")
    if re.search(r"\bwhat(?:'s| is) on\b", low):
        parsed_f = parse_query_filters(msg)
        if parsed_f.get("platform") or parsed_f.get("free_to_watch"):
            return ParsedAction(
                tool_name="search_titles",
                args={"query": msg, "filters": parsed_f},
                preferred_layout="PlatformShelf",
            )

    # 8. Simple filter-only / straightforward request (no negation, no complex multi-clause vibe)
    has_negation = bool(re.search(r"\b(not|except|without|avoid|but)\b", low))
    parsed_f = parse_query_filters(msg)
    if parsed_f and not has_negation and len(msg.split()) <= 7:
        return ParsedAction(
            tool_name="search_titles",
            args={"query": msg, "filters": parsed_f},
        )

    return None
