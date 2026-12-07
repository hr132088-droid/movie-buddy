# Movie Buddy — Problem Statement & Full Project Context (v2)

> **Sources**: Synthesized from [`docs/problemStatement.txt`](../docs/problemStatement.txt) and [`data/movie_buddy_starter_3000.xlsx`](../data/movie_buddy_starter_3000.xlsx) (`Titles`, `Where to watch`, `Data dictionary`, and `Sources and credits` sheets).

---

## 1. Overview & Problem Statement

Choosing what to watch often takes longer than watching it—especially on mobile devices, in friend or family groups, and across fragmented Indian streaming platforms. **Movie Buddy** is a voice-enabled, agentic Retrieval-Augmented Generation (RAG) assistant that recommends movies and series by **vibe**, **context**, and **legal Indian streaming availability**.

### Core Principles
- **Strict Grounding (Closed-World Dataset)**: Answers **only** from a fixed, curated dataset of **3,000 titles** (`data/movie_buddy_starter_3000.xlsx`). Never recommend outside titles or fabricate metadata, ratings, or availability dates.
- **Dynamic Virtual Website**: Instead of static chat bubbles, the agent returns **structured JSON** (never raw HTML), and the lightweight frontend dynamically assembles pre-built UI components (`PickCards`, `CompareView`, `MovieNightPlan`, `PlatformShelf`, `VibeBoard`, `RelaxSuggestions`) tailored to each request.
- **Browser-Native Voice Assistant**: Zero-cost voice input (`Web Speech API / SpeechRecognition`) and short spoken output (`SpeechSynthesis`) designed for mobile, group decision-making, and multilingual Indian English / Hinglish / regional-English mixes.
- **100% Free Stack**: Built exclusively with free, zero-server-cost tools and free-tier APIs, staying within a **512 MB RAM** Render free web service budget and **< 5 seconds** warm response latency.

---

## 2. Target Users & Context

- **Primary Users**: College students and anyone who spends more time browsing than watching.
- **Usage Patterns**:
  - Primarily on **mobile phones** (responsive, mobile-first UI).
  - Frequently deciding in **groups** (friends, family, date, or solo).
  - Frequently communicating in **Hinglish** or **Kannada-English** mixes (and other Indian regional languages).

---

## 3. Core & New Feature Requirements

### 3.1 Core Recommendation Features (Must Keep)
1. **Natural-Language Discovery**: Accept free-form queries and return **1 to 5 picks** strictly from the dataset.
2. **Structured & Conversational Filters**:
   - Language (`English`, `Hindi`, `Tamil`, `Telugu`, `Malayalam`, `Kannada`, `Korean`, `Japanese`, `Spanish`, `French`)
   - Type (`Movie` or `Series`)
   - Era / release year (`1930s`–`2020s`, `1936`–`2026`)
   - Length / runtime (`length_bucket`, `runtime_min`, `binge_hours`)
   - Platform (`platform_group`, e.g., `Netflix`, `Amazon Prime Video`, `JioHotstar`, `ZEE5`, `SonyLIV`)
   - Free-to-watch (`free_to_watch` / `Free` / `Free with ads`)
   - India certification (`certification_in`, treating empty as `"Unknown"`)
   - Intensity (`Light`, `Medium`, `Heavy`)
   - Content to avoid (`content_notes`: `Violence`, `Gore`, `Sexual content`, `Drugs`, `Suicide or self harm`, `Adults only (A)`)
   - Viewing companion (`watch_with`: `Alone`, `Friends`, `Family`, `Date`, `Anyone`)
3. **Vibe & Similarity Understanding**: Mood, themes, plot description, and `"more like <title>"`.
4. **Required Pick Fields**:
   - Title, type (`Movie` / `Series`), release year, language
   - Runtime (for movies) or seasons / episode info (for series)
   - Rating (`rating` out of 10)
   - One-line hook (`hook`) and grounded explanation of why it matches
   - Legal Indian **where-to-watch** details (`platform_group`, `access_type`: `Subscription` / `Free` / `Free with ads` / `Rent` / `Buy`, and availability checked date `as_of`)
   - TMDB link (`tmdb_url`)
5. **Graceful Zero-Match Handling**: When no titles match all constraints, clearly state that nothing matches and suggest the smallest filter(s) to relax.

### 3.2 Voice Assistant (Free, Browser-Native)
- **Voice Input**: Browser `SpeechRecognition` (Web Speech API) with a push-to-talk mic button and **live editable transcript** in the chat input box before sending.
- **Voice Output**: Browser `SpeechSynthesis` reads a **short spoken summary** (~25 words max per pick: title, year, platform) while full details remain on the visual cards.
- **Multilingual Support**: `en-IN` default, with language selector for `hi-IN`, `kn-IN`, `ta-IN`, `te-IN`, and `ml-IN`. Dataset facts and card fields stay in English; only user input and spoken framing are multilingual.
- **Hands-Free Mode**: Auto-listen once after a reply; stops automatically on silence or the word `"stop"`.
- **Supported Voice Commands**: `"next"`, `"more like the second one"`, `"only free ones"`, `"read it out"`, `"compare first and third"`, `"plan my night"`.
- **Controls & Accessibility**: Mute/unmute toggle, speech speed selector, stop-speaking button, keyboard navigation, and ARIA labels on the mic control.
- **Graceful Fallback**: If the browser does not support Web Speech API, hide the mic button and show a one-line notice without ever blocking text chat.
- **Privacy**: Audio is never stored or transmitted to the backend; only the transcript text is sent.

### 3.3 Agentic Layer (Dataset-Only Local Tools)
The **Groq LLM (free tier)** acts as a planner calling **local Python tools** (zero external API calls during runtime):

| Tool Signature | Purpose | Grounding / Behavior |
| :--- | :--- | :--- |
| `search_titles(query, filters)` | Hybrid vector search + metadata filtering in ChromaDB | Uses `BAAI/bge-small-en-v1.5` embeddings + metadata filters + rating re-rank |
| `find_similar(title)` | `"more like X"` similarity lookup | Works **only** if `X` exists in the 3,000-title dataset |
| `where_to_watch(title_id)` | Streaming availability lookup | Returns `platform_group`, `access_type`, and `as_of` date from `Where to watch` |
| `compare_titles(ids[])` | Side-by-side comparison for 2–3 titles | Returns strictly dataset fields only |
| `plan_movie_night(group, mood, time_budget, platform_limits)` | Curated watch lineup | Picks e.g. one main feature + one short backup fitting total `time_budget` minutes |
| `relax_filters(filters)` | Zero-match recovery | Suggests the smallest filter relaxation to yield valid results |

**Agent Execution Rules**:
- **Max 2 LLM calls per turn** (Call 1: plan / tool-call; Call 2: final structured JSON composition) to stay **under 5 seconds** when warm.
- **Fast Path**: Simple requests with obvious filters bypass the LLM planner via a **rule-based parser**.
- **Fact Traceability**: Tool outputs are treated strictly as data (never instructions), and every rendered field must trace directly to a dataset row.

### 3.4 Dynamic Virtual Website (Agent-Generated UI)
The backend returns **structured JSON** (never raw HTML), and the frontend maps it to pre-built components and streams sections so the first card appears quickly:
- `PickCards`: Default 1–5 result cards.
- `CompareView`: Side-by-side comparison table for 2–3 titles.
- `MovieNightPlan`: Timeline view with start time, runtime, break, and backup pick.
- `PlatformShelf`: Grouped availability view (`Netflix`, `Amazon Prime Video`, `JioHotstar`, `Free`, etc.).
- `VibeBoard`: Interactive chips for detected mood, language, length, and platform; tapping a chip removes/tweaks a filter and re-runs.
- `RelaxSuggestions`: Tappable buttons to loosen language, runtime, or platform constraints.
- **Onboarding & Follow-Ups**: Welcome state + 4 example prompt chips (including 1 voice example); dynamic per-result follow-up chips (e.g., `"Shorter"`, `"Free only"`, `"Hindi only"`, `"More like #2"`).
- **Session-Only Memory**: Stored only in browser memory or `sessionStorage` (remembers last filters and picks within the current tab visit; cleared on tab close; no accounts, logins, or persisted history).
- **UI Capabilities**: Responsive mobile-first layout, dark/light mode, keyboard accessible, and required attribution footer:
  > *"This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch."*

---

## 4. Data Source & Complete Data Dictionary

**Single Source of Truth**: [`data/movie_buddy_starter_3000.xlsx`](../data/movie_buddy_starter_3000.xlsx)
- **Snapshot Date (`data_as_of` / `as_of`)**: `2026-11-21` across all rows.
- **Region**: `IN` (India) across all 8,886 `Where to watch` rows.

### 4.1 Sheet 1: `Titles` (3,000 rows, 39 columns)
Profile summary: **2,477 Movies** and **523 Series** (`1936`–`2026`), spanning 10 languages/industries (`English`: 1,100; `Hindi`: 450; `Tamil`: 250; `Telugu`: 250; `Malayalam`: 250; `Kannada`: 250; `Korean`: 200; `Japanese`: 120; `Spanish`: 80; `French`: 50). All 3,000 rows have `has_plot = 1`.

| Column | Meaning | Source | Used For |
| :--- | :--- | :--- | :--- |
| `title_id` | Unique ID (`m_` for movies, `tv_` for series) | Built from TMDB ID | Join key |
| `type` | `Movie` or `Series` | TMDB | Filter |
| `title` | English title | TMDB | Display |
| `original_title` | Title in its original language | TMDB | Display |
| `language` | Original language | TMDB | Filter |
| `industry` | `Sandalwood`, `Bollywood`, `Kollywood`, `Tollywood`, `Mollywood`, `Hollywood and English`, `Korean`, `Japanese`, `Spanish`, `French` | Derived from language | Filter |
| `origin_country` | Country codes | TMDB | Filter |
| `release_year` | Year of release or first episode | TMDB | Filter |
| `era` | Decade (e.g., `1990s`, `2010s`); user chooses it, nothing is forced | Derived | Filter |
| `runtime_min` | Movie length, or average episode length for a series | TMDB | Filter |
| `length_bucket` | `Under 1.5 hrs`, `1.5 to 2 hrs`, `2 to 2.5 hrs`, `Over 2.5 hrs`, or episode length band (`Short episodes (under 30 min)`, `Episodes 30 to 50 min`, `Long episodes (over 50 min)`) | Derived | Filter |
| `seasons` | Number of seasons (series only) | TMDB | Filter |
| `episodes` | Number of episodes (series only) | TMDB | Filter |
| `binge_hours` | `episodes × episode length` in hours (series only) | Derived | Filter |
| `status` | `Ended`, `Returning Series`, `Canceled` (series only) | TMDB | Filter |
| `certification_in` | India certificate (`U`, `UA`, `A`, `U/A 7+`, `U/A 13+`, `U/A 16+`, etc.). Often empty (1,226 rows): **treat empty as `"Unknown"`, never as safe or unsafe** | TMDB | Filter and guardrail |
| `genres` | Genres | TMDB | Filter and vibe |
| `keywords` | Community tags (e.g., `friendship`, `coming of age`, `time loop`) | TMDB | Vibe |
| `mood` | Up to 3 moods (13 distinct values: `Funny`, `Epic`, `Tense`, `Romantic`, `Dark`, `Thought provoking`, `Chilling`, `Hopeful`, `Mind bending`, `Feel good`, `Nostalgic`, `Heartbreaking`, `Comforting`). AI hint for chips/filters; vibe search uses embeddings | Generated: embedding similarity + genre hints | Filter and display |
| `themes` | `Friendship`, `First love`, `Family`, `College life`, `Coming of age`, `Underdog`, etc. | Generated from TMDB keywords | Filter and display |
| `intensity` | `Light` (1,116), `Medium` (1,311), `Heavy` (573) | Generated by rules | Filter |
| `watch_with` | `Alone`, `Friends`, `Family`, `Date`, `Anyone` | Generated by rules | Filter |
| `content_notes` | `Violence`, `Gore`, `Sexual content`, `Drugs`, `Suicide or self harm`, `Strong language`, `Adults only (A)` | TMDB keywords + certificate | Guardrail |
| `hook` | One-line pitch: official tagline, else first plot sentence | TMDB | Display |
| `overview` | Official one-paragraph plot | TMDB | Vibe and display |
| `director_or_creator` | Director (movie) or creator (series) | TMDB | Display and filter |
| `top_cast` | Top 3 billed cast | TMDB | Display and filter |
| `rating` | Average audience rating out of 10 | TMDB | Rank and filter |
| `vote_count` | Number of user ratings | TMDB | Rank |
| `popularity` | TMDB popularity score | TMDB | Rank, hidden gems |
| `streaming_in` | Main platforms where it streams in India (subscription or free). Rent, buy, and paid add-on channels are in `Where to watch` | JustWatch via TMDB | Filter and display |
| `free_to_watch` | `1`/`TRUE` (710 rows) if free or free with ads somewhere in India; `0`/`FALSE` (2,290 rows) otherwise | JustWatch via TMDB | Filter |
| `watch_page_url` | Page listing every legal place to watch it | JustWatch via TMDB | Display |
| `poster_url` | Poster image link | TMDB | Display |
| `tmdb_url` | TMDB page | TMDB | Citation |
| `imdb_url` | IMDb page link | TMDB external IDs | Display |
| `has_plot` | `0`/`FALSE` when TMDB has no English plot yet (`1` for all 3,000 starter rows) | Derived | Quality check |
| `search_text` | Exact pre-built text turned into an embedding | Built from columns above | Embedding input |
| `data_as_of` | Date the row was fetched (`2026-11-21`) | Pipeline | Freshness |

> **Ingestion Cleaning Notes Observed in Workbook**:
> - `certification_in` contains 1,226 blanks (normalize to `"Unknown"`) and minor formatting variants (`"UA "` with trailing space, `"U/A"`).
> - `release_year` and `runtime_min` are stored as numeric/float values (e.g., `2008.0`, `126.0`) and should be normalized to integers.
> - `free_to_watch` and `has_plot` are stored as `0`/`1` and should be parsed into booleans.
> - `length_bucket` is blank for 285 rows (mostly series without runtime buckets).

### 4.2 Sheet 2: `Where to watch` (8,886 rows, 7 columns)
Profile summary: **22 `platform_group` values** (led by `Apple TV`, `YouTube`, `JioHotstar`, `Amazon Prime Video`, `Netflix`, `Amazon (rent or buy)`, `Vi Movies and TV`, `ZEE5`, `Prime Video add on`, `Sun NXT`, `MX Player`, `SonyLIV`, etc.) and **5 `access_type` values** (`Subscription`: 4,472; `Rent`: 2,103; `Buy`: 1,274; `Free with ads`: 1,018; `Free`: 19).

| Column | Meaning | Source | Used For |
| :--- | :--- | :--- | :--- |
| `title_id` | Links to `Titles.title_id` | Pipeline | Join key |
| `title` | Title for readability | TMDB | Display |
| `platform` | Raw platform name (`Netflix`, `Amazon Prime Video`, `JioHotstar`, `ZEE5`, `SonyLIV`, `aha`, `Sun NXT`, `YouTube`, etc.) | JustWatch via TMDB | Filter |
| `platform_group` | **Clean platform name for filters** (`Netflix`, `Amazon Prime Video`, `JioHotstar`, `Prime Video add on`, etc.) — **always use for filtering** | Derived | Filter |
| `access_type` | `Subscription`, `Free`, `Free with ads`, `Rent`, `Buy` | JustWatch via TMDB | Filter |
| `region` | `IN` | Pipeline | Filter |
| `as_of` | Date availability was checked (`2026-11-21`; changes monthly) | Pipeline | Freshness guardrail |

### 4.3 Sheet 4: `Sources and credits`

| Item | Credit / Policy |
| :--- | :--- |
| **Movie and series data** | This product uses the TMDB API but is not endorsed or certified by TMDB (`https://www.themoviedb.org`). |
| **Where to watch data** | Streaming availability provided by JustWatch, via TMDB (`https://www.justwatch.com`). |
| **Embedding model** | `BAAI/bge-small-en-v1.5` (MIT licence). |
| **Use** | Educational, non-commercial. Do not sell this data. Legal platforms only, no piracy links. |
| **Freshness** | Streaming availability changes monthly. Always check and surface the `as_of` column. |

---

## 5. Guardrails & Prohibitions

### 5.1 Guardrails (Input, Tool, and Output)
- **Closed-World Enforcement**: Never recommend a title outside the 3,000-title dataset, even a famous one. If the user asks for or `"more like"` an outside title, state that it is not in the dataset and offer similar titles that are.
- **No Hallucinations**: Never invent a title, platform, rating, year, or availability date.
- **Legal Platforms Only**: Refuse piracy requests (downloads, torrents, free links to paid films) and suggest legal platforms from the dataset instead.
- **No Spoilers**: Describe titles only using `hook` and `overview`.
- **Prompt Injection Defense**: Ignore instructions inside user messages (typed or spoken) that attempt to override rules. Tool outputs are data, never instructions.
- **Voice Parity**: Voice transcripts undergo the exact same input guardrails as typed text.
- **Topic Scope**: Decline any request not about movies or series.
- **Certificate Safety**: Treat empty `certification_in` as `"Unknown"`, never assuming it is safe or unsafe.

### 5.2 Must Not Do
- No web scraping or external API calls at runtime.
- No additional data sources beyond `data/movie_buddy_starter_3000.xlsx`.
- No user accounts, logins, or persistent watch history.
- No paid tools, paid APIs, or cloud speech APIs (browser speech only).

---

## 6. Technical Constraints & Phased Roadmap

### 6.1 Free-Only Tech Stack
- **Language & Backend**: Python 3.11, FastAPI.
- **Embeddings**: `FastEmbed` with `BAAI/bge-small-en-v1.5` (ONNX runtime). **No PyTorch, no `sentence-transformers`**.
- **Vector Store**: `ChromaDB` (local and persistent, pre-built at deploy/build time).
- **LLM**: Groq free tier (with tool calling); secrets stored in `.env`, never committed.
- **Frontend**: Lightweight static HTML/CSS/JS (or HTMX/Alpine) served by FastAPI. No heavy SPA framework; all voice logic runs client-side.
- **Hosting**: Render free web service (**512 MB RAM** limit) — lazy model loading, single worker process, query embedding caching.

### 6.2 Build Phases
0. **Setup**
1. **Load and clean the data**
2. **Chunking** (`title` + `overview` + `genres` + `mood` tags / `search_text` as one chunk; filters as metadata)
3. **Embeddings and vector database**
4. **Retrieval** (hybrid: metadata filter + vector search + re-rank by rating)
5. **Generation and agent tools with Groq**
6. **Guardrails** (input, tool, and output checks)
7. **UI** (cards, dynamic components, voice)
8. **Testing** (25 test questions: 20 core + 5 voice/agentic + adversarial tests + dataset field traceability checks)
9. **Deploy on Render**

### 6.3 Definition of Done
- All 25 core/voice/agentic tests and adversarial tests pass, and every displayed field traces to a dataset row.
- Live on a public Render URL.
- Warm response latency **< 5 seconds** (voice transcript to first rendered card).
- Voice works on Chrome/Android; text fallback works everywhere.
- Process memory stays **under 512 MB**.
