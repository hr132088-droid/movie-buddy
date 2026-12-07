# Movie Buddy

Voice-enabled, agentic RAG assistant that recommends movies and series by vibe and legal Indian streaming availability from a fixed 3,000-title dataset.

## Setup (Phase 0)

1. Create and activate a Python 3.11 virtual environment:
   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
2. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
3. Configure environment variables:
   ```powershell
   Copy-Item .env.example .env
   ```
   Fill in `GROQ_API_KEY` and `GROQ_MODEL` in `.env` (never commit `.env`).

## Run (Single Worker)

```powershell
uvicorn app.main:app --port 8000 --workers 1
```

Verify health:
```powershell
curl http://localhost:8000/health
```
