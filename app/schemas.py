"""Pydantic schemas for structured Movie Buddy responses (never raw HTML)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

LayoutType = Literal[
    "PickCards",
    "CompareView",
    "MovieNightPlan",
    "PlatformShelf",
    "RelaxSuggestions",
    "Message",
]


class SessionContext(BaseModel):
    """Stateless session context passed in from browser sessionStorage."""

    last_filters: dict[str, Any] = Field(default_factory=dict)
    last_picks: list[dict[str, Any]] = Field(default_factory=list)
    last_query: str = ""
    offset: int = 0


class ChatRequest(BaseModel):
    """Incoming POST /chat payload."""

    message: str = Field(..., min_length=1, max_length=500)
    context: SessionContext = Field(default_factory=SessionContext)


class VibeChip(BaseModel):
    """Tappable filter/vibe chip."""

    key: str
    label: str
    value: Any


class WhereToWatchOption(BaseModel):
    """Indian streaming availability row from catalog.db."""

    platform_group: str
    access_type: str
    region: str
    as_of: str


class PickCard(BaseModel):
    """Grounded movie/series card."""

    title_id: str
    title: str
    type: str
    release_year: int
    language: str
    runtime_min: int | None = None
    seasons: int | None = None
    rating: float | None = None
    rating_label: str = "not rated"
    certification_in: str
    certificate_note: str | None = None
    hook: str | None = None
    overview: str | None = None
    why_matches: str
    tmdb_url: str
    poster_url: str | None = None
    watch_page_url: str | None = None
    where_to_watch: list[WhereToWatchOption] = Field(default_factory=list)
    matched_signals: dict[str, Any] = Field(default_factory=dict)


class MovieNightPlanData(BaseModel):
    """Lineup returned by plan_movie_night."""

    main: PickCard | None = None
    backup: PickCard | None = None
    total_runtime_min: int = 0
    time_budget: int = 0
    note: str | None = None


class RelaxSuggestionItem(BaseModel):
    """Single-constraint relaxation suggestion."""

    relaxed_filter: str
    removed_value: Any
    matching_count: int


class AgentMetadata(BaseModel):
    """Execution telemetry exposed in response."""

    llm_calls: int = 0
    source: Literal["llm", "fallback"] = "fallback"
    tool_used: str = ""
    finish_reason: str | None = None
    timings_ms: dict[str, float] = Field(default_factory=dict)
    rate_limit_headers: dict[str, str] = Field(default_factory=dict)
    guardrail_report: dict[str, int] = Field(default_factory=dict)


class ChatResponse(BaseModel):
    """Top-level structured UI response."""

    layout: LayoutType
    vibe_chips: list[VibeChip] = Field(default_factory=list)
    picks: list[PickCard] = Field(default_factory=list)
    comparison: list[PickCard] = Field(default_factory=list)
    plan: MovieNightPlanData | None = None
    platform_groups: dict[str, list[PickCard]] = Field(default_factory=dict)
    relax_suggestions: list[RelaxSuggestionItem] = Field(default_factory=list)
    notice: str | None = None
    follow_up_chips: list[str] = Field(default_factory=list)
    spoken_summary: str = ""
    updated_context: SessionContext = Field(default_factory=SessionContext)
    metadata: AgentMetadata = Field(default_factory=AgentMetadata)
