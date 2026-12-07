"""FastAPI entrypoint for Movie Buddy (lazy imports keep /health RSS low)."""

from __future__ import annotations

import os
from dotenv import load_dotenv
from fastapi import FastAPI
import psutil

from app.schemas import ChatRequest, ChatResponse

load_dotenv()

app = FastAPI(title="Movie Buddy", version="0.2.0")


@app.get("/health")
def health() -> dict[str, str | float]:
    """Return service health status and current process RSS memory in MB."""
    process = psutil.Process(os.getpid())
    rss_mb = round(process.memory_info().rss / (1024 * 1024), 2)
    return {"status": "ok", "rss_mb": rss_mb}


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    """Handle natural-language / voice-transcript requests via bounded Groq agent."""
    from app.agent import run_agent

    return run_agent(request)
