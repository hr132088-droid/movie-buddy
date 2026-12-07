# Chunking Strategy — Movie Buddy (Phase 2)

## 1. What the Real Data Looks Like

Before picking a chunking strategy, we measured all text fields across the **3,000 cleaned titles** in [`storage/catalog.db`](../../storage/catalog.db) / [`data/clean/titles_with_availability.json`](../clean/titles_with_availability.json):

| Field | Present (of 3,000) | Empty | Min Chars | Avg Chars | Max Chars | Avg Words | Max Words |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `title` | 3,000 | 0 | 1 | 14.3 | 68 | 2.4 | 12 |
| `genres` | 2,972 | 28 | 4 | 21.8 | 69 | 2.9 | 10 |
| `mood` | 3,000 | 0 | 4 | 15.8 | 46 | 2.2 | 6 |
| `themes` | 1,714 | 1,286 | 5 | 15.7 | 61 | 2.4 | 10 |
| `hook` | 3,000 | 0 | 2 | 68.3 | 384 | 11.8 | 62 |
| `overview` | 3,000 | 0 | 35 | 242.8 | 997 | 41.0 | 173 |
| `keywords` | 2,368 | 632 | 3 | 141.6 | 411 | 17.6 | 54 |

Key observations:
- Every overview is short: **41 words on average** and **173 words at most** (`997` characters). Even combined with title, genres, mood, themes, hook, and keywords, the longest title is ~219 words (~300 tokens), well inside `BAAI/bge-small-en-v1.5`'s **512-token** limit.
- For **493 titles**, `hook` and `overview` are identical (a single-sentence plot), so skipping `hook` when `hook == overview` avoids repeating the exact same text twice.

---

## 2. Comparing the Options

| Option | Pros | Cons | Fit for 512 MB RAM & Vibe Search |
| :--- | :--- | :--- | :--- |
| **A. One chunk per title**<br/>(`title` + `genres` + `mood` + `themes` + `hook` + `overview` + `keywords`) | - 1-to-1 match with `title_id` (no deduplication needed)<br/>- Smallest index (`3,000` vectors)<br/>- Keeps plot, mood, and themes together in one vector | - Very long multi-topic descriptions could blur subtle details (not an issue here since max is 219 words) | **Best fit**: fits easily in 512 MB RAM, fast retrieval, and keeps full vibe context intact. |
| **B. Several chunks per title**<br/>(e.g., 1 chunk for plot + 1 chunk for mood/themes) | - Could weight plot vs. mood separately | - Doubles/triples vector count (`6,000–9,000` vectors) and RAM usage<br/>- Retrieval must deduplicate multiple hits per `title_id`<br/>- Splits short mood tags away from the plot that explains them | **Poor fit**: unnecessary memory and complexity for 41-word overviews. |
| **C. Sentence or token-window splitting** | - Useful for long documents (books, transcripts, articles > 512 tokens) | - Fragments short 2–4 sentence movie plots into tiny, context-poor pieces<br/>- Requires re-grouping chunks back to `title_id` | **Poor fit**: no overview exceeds 173 words, so splitting hurts coherence for zero benefit. |

---

## 3. Recommended Strategy: Option A (One Chunk per Title)

We choose **Option A: One chunk per title** (`chunk_id = title_id`).

### Why this fits vibe search
When a user asks for *"something light about friendship"* or *"a nostalgic college movie with an underdog story"*, the clues are spread across **multiple fields at once**:
- `mood` gives `"Light"` or `"Nostalgic"`
- `themes` gives `"Friendship"` or `"College life"`
- `genres` gives `"Comedy, Drama"`
- `overview` and `keywords` describe the actual story and vibe.

Putting all of those signals into **one short paragraph** lets the embedding model understand the whole movie as a single concept, rather than forcing a plot-only chunk or mood-only chunk to guess the rest. And because every chunk ID equals `title_id`, every search hit maps directly to one movie or series.

### Why filters belong in metadata, NOT in the embedding text
Hard constraints like **language** (`Kannada`, `Hindi`), **platform** (`Netflix`, `JioHotstar`), **runtime** (`< 90 min`), **certificate** (`UA`, `Unknown`), and **free_to_watch** (`true`/`false`) are **exact yes/no rules**, not fuzzy vibes:
1. **Semantic search is fuzzy, not exact**: Putting `"Netflix"` or `"126 min"` inside the text does not guarantee a hard filter—a vector search for *"Netflix comedy"* might still rank a Prime Video movie higher if its plot matches slightly better.
2. **Noise hurts vibe matching**: Words like `"English"`, `"Amazon Prime Video"`, or `"UA"` add extra tokens that don't describe the story mood and can bias similarity scores toward certain languages or platforms.
3. **Metadata filtering is exact and instant**: Storing filters as structured metadata lets ChromaDB enforce `language == "Kannada"` or `platform_groups contains "|netflix|"` deterministically before ranking by vibe.

### What would make us change this strategy later
We would revisit Option A only if:
1. **Longer text is added** (e.g., full Wikipedia plot summaries, critic reviews, or user reviews exceeding ~400 words / 512 tokens), which would require Option C (sliding-window splitting).
2. **Dataset size grows 20×–50×** (e.g., 100,000+ titles), where a 512 MB RAM budget could require sharding or decoupling dense metadata from ChromaDB.
3. **Separate retrieval modes diverge** (e.g., searching actors/directors vs. plot vibes independently), where Option B or a dedicated lexical/BM25 index might help.
