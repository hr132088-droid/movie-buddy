# Decision Record (P3.1): Embedding Model & Vector Database

> **Status**: Confirmed (matches Phase 3 implementation in [`app/embeddings.py`](../app/embeddings.py) and [`scripts/build_index.py`](../scripts/build_index.py))  
> **Scope**: 3,000 movie/series chunks (`min=78`, `avg=501.69`, `max=1,343` chars; `max=218` words, measured in [`data/processed/chunking_report.json`](../data/processed/chunking_report.json)), running locally on CPU with no runtime API key, no PyTorch, no `sentence-transformers`, and **≤ 512 MB RAM** on Render free tier.

---

## 1. Measured Baseline (From This Project)

- **Index build** (`scripts/build_index.py`): `3,000` vectors (`384-d`) built in `201.64 s`; offline build RSS moved from `516.38 MB` (at 250 chunks) to a peak of **`695.33 MB`** (at 2,250 chunks), finishing at `616.94 MB`.
- **Runtime memory** (measured query run): `68.26 MB` baseline → `89.23 MB` after opening `ChromaDB` (`3,000` vectors) → **`247.88 MB`** after lazy-loading `FastEmbed` + first `embed_query` → **`248.28 MB`** after a repeat cached query (`lru_cache(maxsize=256)`).
- **Offline model load**: `3.85 s` from local `storage/fastembed_cache` (measured on Windows laptop).
- **Sample similarity search** (`"college friendship comedy"`): returned `tv_18347` *Community* (`dist=0.2480`), `m_138122` *Student of the Year* (`0.2655`), `m_57214` *Project X* (`0.2787`), `tv_1668` *Friends* (`0.2789`), `m_38365` *Grown Ups* (`0.2860`).

---

## 2. Three-Way Comparison

Every figure below is explicitly labeled as **measured in this project** (or **package metadata** from installed `fastembed==0.9.1`) vs. **estimate** (not installed/benchmarked here).

| Criterion | Option 1: `FastEmbed` `bge-small-en-v1.5` (ONNX) + `ChromaDB` *(Current)* | Option 2: `FastEmbed` `all-MiniLM-L6-v2` (ONNX) + `FAISS-cpu` | Option 3: `FastEmbed` `bge-small-en-v1.5` + NumPy `.npy` + SQLite |
| :--- | :--- | :--- | :--- |
| **Embedding dimension** | `384` *(measured in this project)* | `384` *(package metadata)* | `384` *(measured in this project)* |
| **Needs API key or PyTorch?** | **No** (`ONNX` quantized, `0.067 GB` model) *(measured / package metadata)* | **No** (`ONNX`, `0.09 GB` model) *(package metadata)* | **No** (`ONNX`, `0.067 GB` model) *(measured / package metadata)* |
| **Search quality (short English descriptions)** | **High**: 512-token limit fits all 3,000 chunks (`max=218` words); verified strong hits above *(measured in this project)* | **Moderate–Good**: 256-token truncation *(package metadata)* risks clipping longest chunks (`~218` words) *(estimate)* | **High**: identical embeddings to Option 1; exact cosine dot-product *(estimate)* |
| **Expected runtime RAM** | **`248.28 MB`** after lazy load + query (`89.23 MB` before model load) *(measured in this project)* | ~`230–270 MB` (`0.09 GB` model + FAISS index; FAISS-cpu not installed here to measure) *(estimate)* | ~`215–240 MB` (`3000×384×4B` ≈ `4.4 MB` `.npy` array, no Chroma server/HNSW layer) *(estimate)* |
| **Metadata filtering support** | **Built-in** `where` scalar/bool filtering + string matching *(verified in ChromaDB 1.5.9)* | **None native** — requires custom ID-map + SQLite/Python post-filtering *(estimate)* | **Full SQL** via `storage/catalog.db` + NumPy mask *(estimate)* |
| **Persistence** | **Built-in** local directory (`storage/chroma`) *(measured in this project)* | Manual `faiss.write_index` + separate ID/metadata store *(estimate)* | Manual `np.save` `.npy` + existing `storage/catalog.db` *(estimate)* |
| **Build-time memory** | **`695.33 MB` peak** (`201.64 s` for 3,000 chunks) *(measured in this project)* | ~`550–650 MB` (`all-MiniLM` + FAISS build; not measured) *(estimate)* | ~`400–520 MB` (no Chroma HNSW build overhead; not measured) *(estimate)* |
| **Cold-start time on Render** | Fast server bind (`~1–2 s`); `~4–10 s` on first query (`3.85 s` local model load measured + Render free CPU variance) *(estimate)* | Similar to Option 1 (`~4–10 s` first query) *(estimate)* | Fastest (`~3–8 s`: `4.4 MB` `.npy` mmap + `FastEmbed` load) *(estimate)* |
| **Overall fit for Render free tier** | **Strong runtime fit** (`248 MB` < `512 MB`), **needs offline/CI build mitigation** for `695 MB` build peak | **Poorer fit**: adds `faiss-cpu` dependency, loses built-in metadata filtering, and truncates at 256 tokens | **Strong lightweight fallback** if ChromaDB RAM or build limits ever tighten |

---

## 3. Recommendation: Option 1 (`FastEmbed` `BAAI/bge-small-en-v1.5` + `ChromaDB`)

**Pick Option 1** — which **matches what we already built in Phase 3**. We do **not** need to redo or swap anything right now.

### Why it wins for vibe search
When a user asks for *"something light about friendship"*, the search engine must compare subtle mood words against short 2–4 sentence movie plots (`avg=75.7` words, `max=218` words). `BAAI/bge-small-en-v1.5` supports **512 tokens** (so zero plots are cut off, unlike `all-MiniLM-L6-v2`'s 256-token cap), runs on quantized **ONNX** (`67 MB` on disk, no PyTorch), and pairs with `ChromaDB`'s built-in persistence and metadata filtering (`language`, `certification_in`, `free_to_watch`, `runtime_min`) in one clean local store.

### Biggest risk on Render free tier (and how to handle the `695 MB` build peak)
- **The risk**: While **runtime RAM is safe at `248.28 MB`** (leaving > 260 MB of headroom under 512 MB), **offline index building peaked at `695.33 MB`**. If Render runs `scripts/build_index.py` inside a 512 MB build container, the build could hit an OOM error.
- **What to do about it**:
  1. **Do not encode during Render web startup** (already handled by keeping ingestion offline).
  2. **Prefer pre-building `storage/chroma` in CI (e.g., GitHub Actions) or locally** and shipping/pulling the pre-built index artifact on deploy, OR lower build-time memory (`upsert_batch=100`, `gc.collect()` per batch, and avoiding keeping all chunk strings in memory at once) if building inside Render.

### When we would switch later
- **Switch to Option 3 (NumPy `.npy` + SQLite)** if Render's runtime or build container ever pushes closer to 512 MB after adding Groq/FastAPI middleware, since 3,000 × 384 float32 vectors are only ~4.4 MB in NumPy and brute-force cosine similarity over 3,000 rows takes ~1 ms.
- **Switch to Option 2 (`FAISS-cpu`) or a hosted vector DB** only if the catalog grows far beyond 3,000 titles (e.g., 100,000+ titles) where brute-force scan latency becomes noticeable.

### Keeping the vector backend swappable behind one small function
In Phase 4 (`app/retrieval.py` / `app/tools.py`), never let the Groq agent, FastAPI routes, or UI import `chromadb` directly. Hide all vector search behind **one thin adapter function**, for example:

```python
def search_vectors(
    query_vec: list[float],
    where: dict | None = None,
    top_k: int = 25,
) -> list[tuple[str, float]]:
    """Return [(title_id, similarity_score), ...] from the active vector store."""
```

Because every downstream tool only receives `(title_id, similarity_score)` pairs and fetches full details from `storage/catalog.db`, swapping `ChromaDB` for NumPy or `FAISS` later requires changing **only that single function**.
