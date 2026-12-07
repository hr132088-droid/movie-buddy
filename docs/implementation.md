# Movie Buddy — Phased Implementation Plan

> Derived from [`docs/problemStatement.md`](./problemStatement.md) and [`docs/architecture.md`](./architecture.md).  
> **Workflow rule**: Work phase by phase. After each phase, verify the exit criteria before moving on, and ask before adding any dependency outside the approved free stack.

---

## Free Stack & Hard Limits Reference

| Layer | Approved Free Choice | Hard Limits & Constraints |
| :--- | :--- | :--- |
| **Runtime** | Python 3.11, FastAPI, Uvicorn | Single worker (`--workers 1`), **≤ 512 MB RAM** on Render free tier |
| **Embeddings** | `FastEmbed` + `BAAI/bge-small-en-v1.5` (ONNX, MIT) | **No PyTorch**, **no `sentence-transformers`**; lazy-load online; cache query vectors |
| **Vector Store** | `ChromaDB` (local persistent) | Pre-built offline during build/deploy; 1 document per `title_id` (3,000 total) |
| **LLM** | Groq free tier (tool calling) | **Max 2 LLM calls/turn** (planner + composer); **< 5 s** warm latency; `.env` only |
| **Voice** | Browser Web Speech API (`SpeechRecognition` & `SpeechSynthesis`) | **\$0 / client-side only**; no cloud speech APIs; never send or store audio |
| **Frontend** | Lightweight static HTML/CSS/JS (or HTMX/Alpine) served by FastAPI | No heavy SPA framework; `sessionStorage` only (no accounts/history) |
| **Data Source** | `data/movie_buddy_starter_3000.xlsx` (`Titles` + `Where to watch`) | Closed-world only; no scraping or external runtime APIs; `as_of` = `2026-11-21` |

---

## Phase 0: Setup

- **Goal**: Establish a reproducible Python 3.11 workspace, dependency manifest, environment configuration, and repository layout strictly adhering to the free-only stack and 512 MB RAM budget.
- **Tasks**:
  1. Create the project structure (`app/`, `scripts/`, `data/`, `docs/`, `static/`, `tests/`, `storage/`).
  2. Pin minimal, free dependencies in `requirements.txt` (`fastapi`, `uvicorn`, `openpyxl`, `fastembed`, `chromadb`, `groq`, `python-dotenv`, `pydantic`, `pytest`, `httpx`) — explicitly excluding PyTorch and `sentence-transformers`.
  3. Create `.env.example` (`GROQ_API_KEY=...`, `GROQ_MODEL=...`, `CHROMA_DIR=./storage/chroma`, `LOOKUP_PATH=./storage/catalog.db`) and `.gitignore` (ignoring `.env`, `.venv/`, `storage/`, `__pycache__/`).
  4. Add a minimal FastAPI `/health` endpoint returning service status and current RSS memory usage for budget tracking.
- **Exit Criteria**:
  - Virtual environment activates on Python 3.11 and installs cleanly without PyTorch.
  - `.env` is gitignored and `GROQ_API_KEY` is never hardcoded or committed.
  - `uvicorn app.main:app` starts and `GET /health` returns HTTP `200` with RSS memory well below 512 MB.

---

## Phase 1: Load and Clean the Data

- **Goal**: Deterministically ingest and normalize all **3,000 `Titles`** and **8,886 `Where to watch`** rows from `data/movie_buddy_starter_3000.xlsx` into a clean, fast local lookup store (SQLite / JSON) as the offline single source of truth.
- **Tasks**:
  1. Build `scripts/ingest_data.py` to read `Titles` (39 columns) and `Where to watch` (7 columns) from `data/movie_buddy_starter_3000.xlsx`.
  2. Apply workbook-verified cleaning rules:
     - Map empty `certification_in` (`1,226` rows) to `"Unknown"` (never treat `"Unknown"` as safe or unsafe) and strip/normalize `"UA "` / `"U/A"` variants.
     - Cast `release_year` (`1936`–`2026`) and `runtime_min` from float strings (e.g., `"2008.0"`) to `int` (preserving nulls where missing).
     - Parse `free_to_watch` and `has_plot` `"0"`/`"1"` flags into booleans (`710` free-to-watch, `3,000` with plots).
     - Handle the `285` blank `length_bucket` rows and series-only columns (`seasons`, `episodes`, `binge_hours`, `status`) cleanly.
  3. Normalize `Where to watch` using `platform_group` (22 clean platform names) as the filter key while preserving `access_type` (`Subscription`, `Free`, `Free with ads`, `Rent`, `Buy`), `region` (`IN`), and `as_of` (`2026-11-21`).
  4. Persist normalized tables + a lowercase/punctuation-stripped title alias map into `storage/catalog.db` (SQLite) for O(1) joins by `title_id`.
- **Exit Criteria**:
  - Ingestion script runs offline with zero errors and logs exact row counts: **3,000 `Titles`** (`2,477` Movies, `523` Series) and **8,886 `Where to watch`** rows.
  - Zero empty `certification_in` values remain (all replaced with `"Unknown"`).
  - Unit check confirms every `Where to watch` `title_id` joins cleanly to `Titles` and preserves `platform_group`, `access_type`, and `as_of`.

---

## Phase 2: Chunking

- **Goal**: Produce one clean semantic search document and one filter-ready metadata payload per title so vector search captures vibe/plot while metadata handles deterministic constraints.
- **Tasks**:
  1. Build `scripts/build_chunks.py` reading from the cleaned Phase 1 catalog.
  2. Define 1 chunk = 1 title (`id = title_id`, e.g., `m_1726`, `tv_...`).
  3. Construct or validate the embedding text (`search_text` enriched/verified with `title`, `release_year`, `language`, `genres`, `keywords`, `mood`, `themes`, `hook`, `overview`) so semantic vibe queries match effectively.
  4. Construct a flat ChromaDB-compatible metadata dictionary per title containing:
     - Scalars/bools: `type`, `language`, `industry`, `release_year`, `era`, `runtime_min`, `length_bucket`, `seasons`, `binge_hours`, `certification_in`, `intensity`, `free_to_watch`, `rating`, `vote_count`, `popularity`, `data_as_of`.
     - Delimited/list helper tags for post/pre-filtering: `platform_groups`, `watch_with`, `mood`, `content_notes`.
- **Exit Criteria**:
  - Exactly **3,000 chunk records** generated with non-empty text and valid `title_id` keys.
  - Every metadata field conforms to ChromaDB primitive types (`str`, `int`, `float`, `bool`) with no `None` values that crash ChromaDB indexing.
  - Spot-check confirms movie and series chunks accurately reflect `hook`, `overview`, `mood`, and `platform_groups`.

---

## Phase 3: Embeddings and Vector Database

- **Decision Selected (per P3.1)**: **FastEmbed (`BAAI/bge-small-en-v1.5`, quantized ONNX, 384-d, MIT)** + **ChromaDB** (persistent local cosine HNSW collection `movie_buddy_titles`).
- **Goal**: Pre-build a persistent local ChromaDB vector index using `FastEmbed` (`BAAI/bge-small-en-v1.5`, ONNX) during offline ingestion so the runtime server never runs heavy bulk indexing, and keep vector search behind a small adapter function so the backend remains swappable.
- **Tasks**:
  1. Build `scripts/build_index.py` using `FastEmbed` (`BAAI/bge-small-en-v1.5`, 384-dim vectors, 512-token window, MIT license, ONNX runtime — no PyTorch, no `sentence-transformers`).
  2. Batch-encode all 3,000 chunks offline and upsert them with their Phase 2 metadata into a persistent local `ChromaDB` collection (`movie_buddy_titles`, `hnsw:space="cosine"`) stored at `storage/chroma` and mirrored to `data/chroma/`.
  3. Implement a lightweight runtime singleton in `app/embeddings.py` that **lazy-loads** `FastEmbed` on first query (`local_files_only=True` once cached in `storage/fastembed_cache`) and wraps query embedding calls in an in-memory `functools.lru_cache(maxsize=256)`.
  4. Add an offline build script (`scripts/build_all.py`) chaining Phases 1 → 2 → 3 for reproducible Render deploy builds.
- **Exit Criteria**:
  - Both `storage/chroma` and `data/chroma` build locally in one command and report `collection.count() == 3000`.
  - A similarity query (e.g., `"college friendship comedy"` or `"family thriller"`) returns relevant dataset titles with 384-d embeddings and valid metadata.
  - Peak runtime RSS memory after lazy-loading `FastEmbed` + querying `ChromaDB` stays comfortably under **512 MB** (measured at **~248 MB**).

---

## Phase 4: Retrieval

- **Goal**: Implement deterministic hybrid retrieval (metadata filtering + ChromaDB vector search + rating/popularity re-ranking + Indian availability join) and all 6 local dataset-only Python tools.
- **Tasks**:
  1. Implement `app/tools.py` with the 6 dataset-only tools backed by `ChromaDB` + `storage/catalog.db`:
     - `search_titles(query, filters)`: Apply metadata filters (`language`, `type`, `era`/`release_year`, `length_bucket`/`runtime_min`, `platform_group`, `free_to_watch`, `certification_in`, `intensity`, `watch_with`, exclude `content_notes`), run vector search (`top_k=25`), re-rank by weighted `similarity + rating + popularity/vote_count`, and return up to **5 picks**.
     - `find_similar(title)`: Resolve `title` strictly against the 3,000-title dataset alias map; if missing, return `in_dataset=False` (never invent or look up outside titles); if present, query ChromaDB using the source title's embedding/text excluding itself.
     - `where_to_watch(title_id)`: Return exact `platform_group`, `access_type`, `region`, and `as_of` rows from `Where to watch`.
     - `compare_titles(ids)`: Return normalized side-by-side dataset fields for 2–3 `title_id`s.
     - `plan_movie_night(group, mood, time_budget, platform_limits)`: Select a compatible lineup (e.g., 1 main feature + 1 short backup/break) whose combined `runtime_min` fits `time_budget`.
     - `relax_filters(filters)`: When `search_titles` returns 0 matches, probe removing/loosening one constraint at a time (`platform_group`, `length_bucket`, `era`, `language`, `free_to_watch`) to suggest the smallest relaxation that yields matches.
  2. Enforce certificate safety: if family/kid-safe filtering is active, exclude `Adults only (A)` and treat `"Unknown"` cautiously (never auto-label `"Unknown"` as kid-safe).
  3. Hydrate every retrieved pick with `where_to_watch`, `hook`, `tmdb_url`, `watch_page_url`, and `poster_url`.
- **Exit Criteria**:
  - All 6 tools run purely locally with zero external API calls.
  - Querying `"more like Interstellar"` (if absent or present) accurately reflects dataset membership; querying an outside title returns `in_dataset=False`.
  - Zero-match queries trigger `relax_filters` and return valid, actionable filter relaxations.
  - Hybrid search + hydration completes in **< 500 ms** warm locally.

---

## Phase 5: Generation with Groq

- **Goal**: Wire the Groq free-tier LLM (`openai/gpt-oss-20b`, `temperature=0.2`, `max_completion_tokens=500`, `reasoning_effort=low`, `timeout=8s`) into a fast, bounded agentic loop (**max 2 LLM calls per turn**) that outputs strictly typed UI JSON and a short spoken summary.
- **Tasks**:
  1. Implement `app/parser.py`: a deterministic rule-based parser for simple filter queries and voice/chip commands (`"next"`, `"only free ones"`, `"more like the second one"`, `"compare first and third"`, `"read it out"`, `"plan my night"`, tapping `VibeBoard`/`RelaxSuggestions` chips) to **bypass Groq Call 1**.
  2. Implement `app/agent.py` using Groq free-tier tool calling:
     - **Call 1 (Planner, skipped on fast path)**: Chooses among the 6 local Python tools and extracts structured filters/mood/Hinglish/Kannada-English intent.
     - **Call 2 (Composer)**: Receives strictly serialized JSON tool outputs and generates grounded `why_matches` explanations, `follow_up_chips`, layout selection (`PickCards`, `CompareView`, `MovieNightPlan`, `PlatformShelf`, `RelaxSuggestions`), and `spoken_summary` (**≤ ~25 words per pick**: title, year, platform).
  3. Define Pydantic schemas (`app/schemas.py`) for the structured JSON response (never raw HTML) and support streaming JSON sections so the first card renders fast.
  4. Handle Groq free-tier rate limits / transient timeouts gracefully with a fast deterministic fallback formatter when tools already returned rows.
- **Exit Criteria**:
  - Simple requests consume **≤ 1 LLM call**; complex vibe/multi-step requests consume **≤ 2 LLM calls**.
  - End-to-end warm response time (request → structured JSON) is consistently **< 5 seconds**.
  - `spoken_summary` stays concise (~25 words per pick) while full metadata stays in card payload fields.

---

## Phase 6: Guardrails

- **Goal**: Enforce strict closed-world grounding, piracy refusal, anti-spoiler rules, and prompt-injection defense across input, tool, and output boundaries for both typed text and voice transcripts.
- **Tasks**:
  1. **Input Guardrail (`app/guardrails.py`)**:
     - Run identically on typed messages and Web Speech transcripts.
     - Detect and block off-topic requests (non-movie/series queries) with a polite scope notice.
     - Detect and refuse piracy/torrent/illegal download requests while optionally offering legal `Where to watch` alternatives if a dataset title is named.
     - Neutralize prompt-injection / system-override phrases (`"ignore previous instructions"`, `"act as..."`, `"recommend any movie even outside..."`).
  2. **Tool & Prompt Isolation**:
     - Wrap tool outputs strictly as untrusted JSON data blocks; system prompt explicitly forbids treating user text or dataset strings as instructions.
     - Ensure `find_similar` and `search_titles` never synthesize titles outside `storage/catalog.db`.
  3. **Output Traceability Guardrail**:
     - Validate every `title_id`, `title`, `release_year`, `rating`, `platform_group`, `access_type`, `as_of`, and `tmdb_url` in the LLM's structured output against `storage/catalog.db`.
     - Reject or overwrite any hallucinated/mismatched field directly from the authoritative dataset row before returning JSON to the client.
     - Enforce no spoilers by restricting plot descriptions to `hook` and `overview`.
- **Exit Criteria**:
  - Prompt-injection, piracy, off-topic, and outside-dataset title queries are cleanly handled 100% of the time.
  - Automated post-validator guarantees **100% field traceability** (zero invented titles, ratings, years, platforms, or availability dates).

---

## Phase 7: UI (Dynamic Virtual Website + Browser Voice)

- **Goal**: Build a mobile-first, responsive, accessible frontend served directly by FastAPI that dynamically renders structured agent JSON and provides free browser-native voice interaction.
- **Tasks**:
  1. Serve the Stitch-designed single-page frontend (`ui/index.html`) directly from FastAPI (`GET /`) on Render's single-worker Python server, keeping `static/` mounted for mock/test assets.
     - Add `IntersectionObserver` scroll-reveal transitions (respecting `prefers-reduced-motion`) and end-to-end `POST /chat` wiring for search forms, example chips, voice transcripts, and Phase 6-validated movie cards.
  2. Implement dynamic layout mapping for all 6 UI components:
     - `PickCards` (1–5 picks with poster, year, language, runtime/seasons, rating, hook, why-it-matches, IN `Where to watch` badges + `as_of` date, TMDB link).
     - `CompareView` (2–3 titles side-by-side table).
     - `MovieNightPlan` (timeline with start time, runtime, break, backup pick).
     - `PlatformShelf` (grouped by `platform_group` / free access).
     - `VibeBoard` (tappable filter chips for mood, language, length, platform to tweak & re-run).
     - `RelaxSuggestions` (tappable buttons to loosen constraints on 0-match results).
  3. Implement welcome state + 4 example prompt chips (including 1 voice example) + dynamic per-result `follow_up_chips` (`"Shorter"`, `"Free only"`, `"Hindi only"`, `"More like #2"`).
  4. Implement client-side Web Speech API (`SpeechRecognition` + `SpeechSynthesis`):
     - Push-to-talk mic button with ARIA labels + live editable transcript in input box.
     - Language selector (`en-IN` default, `hi-IN`, `kn-IN`, `ta-IN`, `te-IN`, `ml-IN`).
     - Hands-free mode (auto-listen once after TTS finishes; stop on silence or `"stop"`).
     - Controls: mute/unmute, speech speed, stop-speaking button.
     - Graceful fallback: hide mic and show a one-line notice if `SpeechRecognition` is unsupported, never blocking text chat.
  5. Add `sessionStorage` context (remembers last filters and picks within tab visit; cleared on tab close), dark/light mode toggle, keyboard accessibility, and mandatory UI footer:
     > *"This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch."*
- **Exit Criteria**:
  - All 6 dynamic components render cleanly from backend JSON on mobile and desktop viewports in dark and light mode.
  - Voice input/output works in Chrome/Android; unsupported browsers gracefully hide the mic while keeping full text/chip functionality.
  - Zero audio leaves the browser; `sessionStorage` clears on tab close; TMDB/JustWatch footer is always visible.

---

## Phase 8: Testing

- **Goal**: Verify functional accuracy, voice/agentic edge cases, adversarial safety, latency, and dataset traceability across a comprehensive automated test suite.
- **Tasks**:
  1. Create `tests/test_dataset_and_tools.py` for Phase 1–4 invariants (3,000 rows, `"Unknown"` certificate handling, `platform_group` joins, all 6 local tools).
  2. Create `tests/test_eval_25.py` covering **25 end-to-end test questions**:
     - **20 core queries**: language, movie/series, era, length, platform, free-to-watch, certificate, intensity, content avoidance, watch-with, vibe/mood, `"more like <title>"`, and zero-match relaxation.
     - **5 voice & agentic queries**: messy voice transcript / Hinglish / Kannada-English mix, `"compare first and third"`, `"plan my night"`, `"more like the second one"`, and multilingual framing.
  3. Create `tests/test_guardrails.py` for **adversarial tests**: prompt injection (typed + simulated voice transcript), piracy request, outside-dataset title (`"more like <missing title>"`), off-topic query, and strict field-by-field dataset traceability assertions.
  4. Benchmark warm request latency (< 5 s) and peak RSS memory (< 512 MB).
- **Exit Criteria**:
  - `pytest` passes **25/25** core + voice/agentic tests and **100%** of adversarial guardrail tests.
  - Every rendered pick field in every test output matches an exact row in `data/movie_buddy_starter_3000.xlsx`.
  - Measured warm latency is **< 5 seconds** and measured RSS memory is **< 512 MB**.

---

## Phase 9: Deploy on Render

- **Goal**: Deploy Movie Buddy publicly on Render's free web service tier with the vector index pre-built at build time and runtime memory safely below 512 MB.
- **Tasks**:
  1. Add `render.yaml` / `Procfile` / `build.sh`:
     - **Build command**: `pip install -r requirements.txt && python scripts/build_all.py` (pre-builds `storage/catalog.db` and `storage/chroma` before startup).
     - **Start command**: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1` (single worker to conserve RAM).
  2. Configure environment variables (`GROQ_API_KEY`, etc.) in Render dashboard secrets (never in repo).
  3. Verify live deployment:
     - Test `/health` RSS memory metric.
     - Run smoke tests across text chat, dynamic UI components (`PickCards`, `CompareView`, `MovieNightPlan`, `PlatformShelf`, `VibeBoard`), and Chrome/Android Web Speech voice flows.
     - Verify warm response time (< 5 s from transcript to first card).
- **Exit Criteria**:
  - App is live on a public Render HTTPS URL (`200 OK` on `/` and `/health`).
  - Warm responses arrive in **< 5 seconds** and service stays **under 512 MB RAM** without OOM restarts.
  - Voice input/output works on Chrome/Android and text fallback works across browsers.
