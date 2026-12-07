"""Centralized configuration loaded from .env (no secret defaults)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    """Runtime settings for Movie Buddy."""

    groq_api_key: str
    groq_model: str
    groq_temperature: float
    groq_max_tokens: int
    groq_reasoning_effort: str
    groq_timeout_s: float
    chroma_dir: Path
    lookup_path: Path


def get_settings() -> Settings:
    """Load settings from .env and environment variables."""
    load_dotenv(ROOT_DIR / ".env")

    chroma_raw = os.getenv("CHROMA_DIR", "./storage/chroma").strip()
    chroma_p = Path(chroma_raw)
    if not chroma_p.is_absolute():
        chroma_p = ROOT_DIR / chroma_p

    lookup_raw = os.getenv("LOOKUP_PATH", "./storage/catalog.db").strip()
    lookup_p = Path(lookup_raw)
    if not lookup_p.is_absolute():
        lookup_p = ROOT_DIR / lookup_p

    return Settings(
        groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
        groq_model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip(),
        groq_temperature=float(os.getenv("GROQ_TEMPERATURE", "0.2")),
        groq_max_tokens=int(os.getenv("GROQ_MAX_TOKENS", "500")),
        groq_reasoning_effort=os.getenv("GROQ_REASONING_EFFORT", "low").strip(),
        groq_timeout_s=float(os.getenv("GROQ_TIMEOUT_S", "8")),
        chroma_dir=chroma_p,
        lookup_path=lookup_p,
    )
