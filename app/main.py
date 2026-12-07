"""FastAPI entrypoint for Movie Buddy (lazy imports keep /health RSS low)."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import psutil

from app.schemas import ChatRequest, ChatResponse

load_dotenv()

ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT_DIR / "static"
UI_DIR = ROOT_DIR / "ui"

app = FastAPI(title="Movie Buddy", version="0.2.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.on_event("startup")
def startup_ensure_catalog() -> None:
    """Auto-build the SQLite catalog from Excel if missing on Render."""
    from app.tools import ensure_catalog_ready

    ensure_catalog_ready()


@app.get("/")
def index() -> FileResponse:
    """Serve the live, agentic Movie Buddy frontend."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health() -> dict[str, str | float]:
    """Return service health status and current process RSS memory in MB."""
    process = psutil.Process(os.getpid())
    rss_mb = round(process.memory_info().rss / (1024 * 1024), 2)
    return {"status": "ok", "rss_mb": rss_mb}


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    """Handle natural-language / voice-transcript requests via guardrails + Groq agent."""
    from app.agent import run_agent
    from app.guardrails import check_input
    from app.schemas import AgentMetadata

    chk = check_input(request.message, request.context)
    if not chk["allowed"]:
        reply = chk["reply"] or "Please ask about a movie or series."
        return ChatResponse(
            layout="Message",
            notice=reply,
            follow_up_chips=["Free Hindi comedy", "Kannada thriller", "Family movie night"],
            spoken_summary=reply,
            updated_context=request.context,
            metadata=AgentMetadata(
                llm_calls=0,
                source="fallback",
                tool_used=f"guardrail:{chk['category']}",
            ),
        )

    safe_req = ChatRequest(message=chk["safe_message"], context=request.context)
    return run_agent(safe_req)
