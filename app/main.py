"""Minimal FastAPI entrypoint for Movie Buddy (Phase 0 Setup)."""

import os
from dotenv import load_dotenv
from fastapi import FastAPI
import psutil

load_dotenv()

app = FastAPI(title="Movie Buddy", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str | float]:
    """Return service health status and current process RSS memory in MB."""
    process = psutil.Process(os.getpid())
    rss_mb = round(process.memory_info().rss / (1024 * 1024), 2)
    return {"status": "ok", "rss_mb": rss_mb}
