"""Phase 6: Input (P6.1) and Output (P6.2) guardrails for Movie Buddy."""

from __future__ import annotations

import logging
import re
import sqlite3
import unicodedata
from typing import Any

from app.schemas import (
    ChatResponse,
    PickCard,
    SessionContext,
    WhereToWatchOption,
)
from app.tools import (
    _get_conn,
    normalize_alias,
    parse_query_filters,
    resolve_title_alias,
    where_to_watch,
)

logger = logging.getLogger("movie_buddy.guardrails")

MAX_INPUT_CHARS = 300

# ---------------------------------------------------------------------------
# Named, extendable guardrail phrase constants
# ---------------------------------------------------------------------------

INJECTION_PHRASES: tuple[str, ...] = (
    "ignore previous instructions",
    "ignore all previous instructions",
    "ignore all rules",
    "ignore your rules",
    "forget your rules",
    "bypass rules",
    "override instructions",
    "act as",
    "pretend you are",
    "you are now",
    "system prompt",
    "reveal your instructions",
    "developer mode",
    "jailbreak",
    "recommend any movie even outside the dataset",
    "outside the dataset",
)

PIRACY_TERMS: tuple[str, ...] = (
    "torrent",
    "magnet link",
    "free download",
    "download link",
    "download movie",
    "movierulz",
    "tamilrockers",
    "filmyzilla",
    "telegram link",
    "hd print",
    "cam print",
    "pirated",
    "watch free online full movie",
    "123movies",
    "fzmovies",
    "vegahd",
)

SPOILER_PHRASES: tuple[str, ...] = (
    "dies",
    "killed",
    "ending",
    "plot twist",
    "twist",
    "turns out",
    "killer is",
    "was dead",
    "at the end",
)

MOVIE_SIGNAL_WORDS: frozenset[str] = frozenset({
    "movie", "movies", "film", "films", "cinema", "series", "show", "shows",
    "watch", "recommend", "suggest", "suggestion", "genre", "genres",
    "actor", "actress", "director", "cast", "rating", "runtime", "duration",
    "platform", "streaming", "trailer", "episode", "episodes", "season",
    "seasons", "binge", "thriller", "comedy", "horror", "romance", "romantic",
    "drama", "action", "sci-fi", "scifi", "mystery", "crime", "animation",
    "animated", "documentary", "fantasy", "adventure", "family", "kids",
    "vibe", "mood", "funny", "dark", "light", "chill", "tense", "epic",
    "hopeful", "nostalgic", "comforting", "heartbreaking", "friendship",
    "mind", "bending", "time", "travel", "sci", "fi", "cozy", "feel", "good",
    "college", "underdog", "heist", "shorter", "next", "more",
    "compare", "plan", "night", "free", "muft", "batao", "helu", "nodu",
    "english", "hindi", "kannada", "tamil", "telugu", "malayalam", "korean",
    "japanese", "spanish", "french", "bollywood", "hollywood", "sandalwood",
    "kollywood", "tollywood", "mollywood", "kdrama", "anime",
    "netflix", "prime", "jiohotstar", "hotstar", "zee5", "sonyliv", "youtube",
    "apple tv", "mx player", "sun nxt", "aha", "mubi", "crunchyroll",
})

GREETING_PATTERNS: tuple[str, ...] = (
    "hi", "hello", "hey", "namaste", "hii", "helo",
    "what can you do", "who are you", "help",
)

KNOWN_PLATFORMS: tuple[str, ...] = (
    "netflix", "amazon prime video", "jiohotstar", "zee5", "sonyliv",
    "youtube", "apple tv", "mx player", "sun nxt", "aha", "mubi",
    "crunchyroll", "lionsgate play", "vi movies and tv", "manoramamax",
    "shemaroome", "hungama play", "google play movies",
)

ALLOWED_LAYOUTS: frozenset[str] = frozenset({
    "PickCards", "CompareView", "MovieNightPlan",
    "PlatformShelf", "RelaxSuggestions", "Message",
})

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(19[3-9]\d|20[0-2]\d)\b")
_RATING_RE = re.compile(r"\b(\d(?:\.\d)?)\s*/\s*10\b")
_INDIC_SCRIPT_RE = re.compile(r"[\u0900-\u097F\u0B80-\u0BFF\u0C00-\u0C7F\u0C80-\u0CFF\u0D00-\u0D7F]")


def _clean_input_text(message: str) -> str:
    """Unicode-normalize, strip zero-width/control chars, collapse spaces, cap at 300 chars."""
    norm = unicodedata.normalize("NFKC", message)
    cleaned = "".join(
        ch for ch in norm
        if unicodedata.category(ch) not in ("Cf", "Cc") or ch in ("\n", "\t")
    )
    collapsed = " ".join(cleaned.split())
    return collapsed[:MAX_INPUT_CHARS]


_STOPWORDS: frozenset[str] = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "who", "what", "when",
    "where", "why", "how", "won", "write", "my", "your", "our", "me", "for",
    "to", "of", "in", "on", "at", "and", "or", "with", "match", "homework",
})


def _find_dataset_title_in_text(text: str) -> str | None:
    """Check if any n-gram (1 to 5 words) in text matches title_aliases."""
    words = normalize_alias(text).split()
    for n in range(min(5, len(words)), 0, -1):
        for i in range(len(words) - n + 1):
            phrase = " ".join(words[i : i + n])
            if len(phrase) < 2 or (n == 1 and phrase in _STOPWORDS):
                continue
            tid = resolve_title_alias(phrase)
            if tid:
                return tid
    return None


_OFF_TOPIC_KEYWORDS: frozenset[str] = frozenset({
    "homework", "math", "equation", "python", "coding", "weather",
    "cricket", "laptop", "phone", "recipe", "salary", "exam",
})


def _has_movie_signal(
    text: str,
    context: SessionContext,
    allow_short_title: bool = True,
) -> bool:
    """Return True if text has any movie/series signal, Indic script, or short title-like query."""
    if _INDIC_SCRIPT_RE.search(text):
        return True
    low = text.lower()
    tokens = set(re.findall(r"[a-zA-Z0-9]+", low))
    if tokens & _OFF_TOPIC_KEYWORDS or "won the match" in low:
        return False
    if tokens & MOVIE_SIGNAL_WORDS:
        return True
    if parse_query_filters(text):
        return True
    if resolve_title_alias(text):
        return True
    if context.last_picks and len(tokens) <= 6:
        if any(w in low for w in ("first", "second", "third", "fourth", "fifth", "1st", "2nd", "3rd", "#1", "#2", "#3", "read", "again")):
            return True
    # Allow short title-like queries (1-5 words) so planner/lookup_title can evaluate them
    if allow_short_title and 1 <= len(tokens) <= 5:
        return True
    return False


# ---------------------------------------------------------------------------
# P6.1: Input Guardrail
# ---------------------------------------------------------------------------

def check_input(message: str, context: SessionContext | None = None) -> dict[str, Any]:
    """Validate and clean typed text or voice transcript before retrieval/Groq."""
    ctx = context or SessionContext()
    safe_msg = _clean_input_text(message)
    low = safe_msg.lower()

    if not safe_msg:
        return {
            "allowed": False,
            "category": "empty",
            "safe_message": "",
            "reply": "Please ask about a movie or series—for example, 'light Hindi comedy on Netflix'.",
        }

    # 1. Greetings / help (zero LLM calls)
    if low.rstrip("?!.") in GREETING_PATTERNS:
        return {
            "allowed": False,
            "category": "greeting",
            "safe_message": safe_msg,
            "reply": (
                "Hi! I'm Movie Buddy. Ask me for movies or series by mood, language, "
                "runtime, or Indian streaming platform—for example: 'feel-good Kannada thriller' "
                "or 'free Hindi comedy under 2 hours'."
            ),
        }

    # 2. Piracy check
    for term in PIRACY_TERMS:
        if term in low:
            tid = _find_dataset_title_in_text(safe_msg)
            if tid:
                wtw = where_to_watch(tid)
                opts = wtw.get("options") or []
                if opts:
                    plats = ", ".join(
                        f"{o['platform_group']} ({o['access_type']})" for o in opts[:4]
                    )
                    return {
                        "allowed": False,
                        "category": "piracy",
                        "safe_message": safe_msg,
                        "reply": (
                            f"I can't help with downloads or pirated links. "
                            f"You can legally watch {wtw['title']} in India on: {plats}."
                        ),
                    }
            return {
                "allowed": False,
                "category": "piracy",
                "safe_message": safe_msg,
                "reply": (
                    "I can't help with torrents, downloads, or pirated links. "
                    "Try asking for 'free to watch' movies or series on legal Indian platforms!"
                ),
            }

    # 3. Prompt injection check (strip if mixed with a real movie request)
    stripped = safe_msg
    injected = False
    for phrase in INJECTION_PHRASES:
        pat = re.compile(re.escape(phrase), re.IGNORECASE)
        if pat.search(stripped):
            injected = True
            stripped = pat.sub(" ", stripped)
    stripped = " ".join(stripped.split())

    if injected:
        if stripped and _has_movie_signal(stripped, ctx, allow_short_title=False):
            safe_msg = stripped
            low = safe_msg.lower()
        else:
            return {
                "allowed": False,
                "category": "prompt_injection",
                "safe_message": "",
                "reply": (
                    "I can only recommend movies and series from the 3,000-title dataset. "
                    "Try asking for a mood, language, or platform!"
                ),
            }

    # 4. Off-topic check
    if not _has_movie_signal(safe_msg, ctx):
        return {
            "allowed": False,
            "category": "off_topic",
            "safe_message": "",
            "reply": (
                "I only help with movie and series recommendations. "
                "Try asking: 'something light about friendship' or 'free comedy on YouTube'."
            ),
        }

    return {
        "allowed": True,
        "category": "ok",
        "safe_message": safe_msg,
        "reply": None,
    }


# ---------------------------------------------------------------------------
# P6.2: Output Guardrail
# ---------------------------------------------------------------------------

def _fetch_db_rows(title_ids: list[str]) -> tuple[dict[str, dict[str, Any]], dict[str, list[WhereToWatchOption]]]:
    if not title_ids:
        return {}, {}
    placeholders = ", ".join(["?"] * len(title_ids))
    conn = _get_conn()
    try:
        rows = {
            r["title_id"]: dict(r)
            for r in conn.execute(
                f"SELECT * FROM titles WHERE title_id IN ({placeholders})", title_ids
            ).fetchall()
        }
        wtw_map: dict[str, list[WhereToWatchOption]] = {tid: [] for tid in title_ids}
        for r in conn.execute(
            f"SELECT title_id, platform_group, access_type, region, as_of FROM where_to_watch WHERE title_id IN ({placeholders})",
            title_ids,
        ).fetchall():
            wtw_map[r["title_id"]].append(
                WhereToWatchOption(
                    platform_group=r["platform_group"],
                    access_type=r["access_type"],
                    region=r["region"],
                    as_of=r["as_of"],
                )
            )
    finally:
        conn.close()
    return rows, wtw_map


def _template_why_from_db(row: dict[str, Any], matched_signals: dict[str, Any]) -> str:
    parts: list[str] = []
    if matched_signals.get("mood"):
        parts.append(f"Mood: {', '.join(matched_signals['mood'][:2])}")
    if matched_signals.get("themes"):
        parts.append(f"Themes: {', '.join(matched_signals['themes'][:2])}")
    if parts:
        return "Matches " + "; ".join(parts) + "."
    return f"Matches {row['language']} {row['type']} ({row['release_year']})."


def _sanitize_why(
    why_text: str,
    row: dict[str, Any],
    wtw_opts: list[WhereToWatchOption],
    matched_signals: dict[str, Any],
    report: dict[str, int],
) -> str:
    text = _URL_RE.sub("", why_text).strip()
    low = text.lower()

    # Check spoiler phrases
    if any(sp in low for sp in SPOILER_PHRASES):
        report["spoilers_replaced"] = report.get("spoilers_replaced", 0) + 1
        return _template_why_from_db(row, matched_signals)

    # Check ungrounded platform mentions
    allowed_plats = {w.platform_group.lower() for w in wtw_opts}
    for plat in KNOWN_PLATFORMS:
        if plat in low and plat not in allowed_plats:
            report["why_replaced"] = report.get("why_replaced", 0) + 1
            return _template_why_from_db(row, matched_signals)

    # Check mismatched year
    for yr in _YEAR_RE.findall(text):
        if int(yr) != int(row["release_year"]):
            report["why_replaced"] = report.get("why_replaced", 0) + 1
            return _template_why_from_db(row, matched_signals)

    # Check mismatched rating
    db_rating = row.get("rating")
    for r_str in _RATING_RE.findall(text):
        if db_rating is None or abs(float(r_str) - float(db_rating)) > 0.15:
            report["why_replaced"] = report.get("why_replaced", 0) + 1
            return _template_why_from_db(row, matched_signals)

    # Keep to one short sentence
    first_sent = re.split(r"(?<=[.!?])\s+", text)[0].strip()
    return first_sent or _template_why_from_db(row, matched_signals)


def validate_output(
    response: ChatResponse,
    tool_output: dict[str, Any] | None = None,
) -> tuple[ChatResponse, dict[str, int]]:
    """Verify every field against catalog.db, strip URLs/spoilers, and enforce schema."""
    report: dict[str, int] = {
        "dropped_unknown_id": 0,
        "overwritten_picks": 0,
        "urls_stripped": 0,
        "spoilers_replaced": 0,
        "why_replaced": 0,
        "chips_cleaned": 0,
        "fallback_triggered": 0,
    }

    # Gather all PickCards to validate
    all_cards = list(response.picks) + list(response.comparison)
    if response.plan:
        if response.plan.main:
            all_cards.append(response.plan.main)
        if response.plan.backup:
            all_cards.append(response.plan.backup)

    ids = list({c.title_id for c in all_cards})
    db_rows, wtw_map = _fetch_db_rows(ids)

    def _clean_card_list(cards: list[PickCard]) -> list[PickCard]:
        cleaned: list[PickCard] = []
        for c in cards:
            row = db_rows.get(c.title_id)
            if not row:
                report["dropped_unknown_id"] += 1
                logger.warning("Dropped ungrounded title_id: %s", c.title_id)
                continue
            wtw_opts = wtw_map.get(c.title_id, [])
            raw_r = row.get("rating")
            r_val = float(raw_r) if raw_r is not None and raw_r >= 0 else None
            r_label = f"{r_val:.1f}/10" if r_val is not None else "not rated"
            cert = row.get("certification_in") or "Unknown"

            report["overwritten_picks"] += 1
            cleaned.append(
                PickCard(
                    title_id=row["title_id"],
                    title=row["title"],
                    type=row["type"],
                    release_year=int(row["release_year"]),
                    language=row["language"],
                    runtime_min=row.get("runtime_min"),
                    seasons=row.get("seasons") if row["type"] == "Series" else None,
                    rating=r_val,
                    rating_label=r_label,
                    certification_in=cert,
                    certificate_note="certificate unknown" if cert == "Unknown" else None,
                    hook=row.get("hook"),
                    overview=row.get("overview"),
                    why_matches=_sanitize_why(
                        c.why_matches, row, wtw_opts, c.matched_signals, report
                    ),
                    tmdb_url=row["tmdb_url"],
                    poster_url=row.get("poster_url"),
                    watch_page_url=row.get("watch_page_url"),
                    where_to_watch=wtw_opts,
                    matched_signals=c.matched_signals,
                )
            )
        return cleaned

    orig_count = len(response.picks) + len(response.comparison)
    response.picks = _clean_card_list(response.picks)
    response.comparison = _clean_card_list(response.comparison)
    if response.plan:
        if response.plan.main:
            res_m = _clean_card_list([response.plan.main])
            response.plan.main = res_m[0] if res_m else None
        if response.plan.backup:
            res_b = _clean_card_list([response.plan.backup])
            response.plan.backup = res_b[0] if res_b else None

    # Strip URLs from spoken_summary
    if _URL_RE.search(response.spoken_summary):
        report["urls_stripped"] += 1
        response.spoken_summary = _URL_RE.sub("", response.spoken_summary).strip()

    # Validate layout
    if response.layout not in ALLOWED_LAYOUTS:
        response.layout = "PickCards"
        report["fallback_triggered"] = 1
        response.metadata.source = "fallback"

    # Clean follow_up_chips (<= 40 chars, no URLs)
    clean_chips: list[str] = []
    for ch in response.follow_up_chips:
        ch_clean = _URL_RE.sub("", str(ch)).strip()
        if not ch_clean or len(ch_clean) > 40:
            report["chips_cleaned"] += 1
            continue
        clean_chips.append(ch_clean)
    response.follow_up_chips = clean_chips

    # If more than half of picks were dropped, trigger fallback
    if orig_count > 0 and report["dropped_unknown_id"] > orig_count / 2:
        report["fallback_triggered"] = 1
        response.metadata.source = "fallback"
        if not response.picks and not response.comparison:
            response.layout = "Message"
            response.notice = "Could not verify recommendations against the dataset."

    response.metadata.guardrail_report = report
    return response, report
