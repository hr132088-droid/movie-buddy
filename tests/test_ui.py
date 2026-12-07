"""Phase 7 tests: static UI serving, asset size/security checks, and mock/chat endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT_DIR / "static"


def test_index_and_static_assets_served() -> None:
    """Verify GET / and static assets load with TMDB/JustWatch footer and no external scripts."""
    tc = TestClient(app)
    res = tc.get("/")
    assert res.status_code == 200
    html = " ".join(res.text.split())
    assert "This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch." in html
    assert 'src="http' not in html.lower()

    for asset in (
        "/static/styles.css",
        "/static/app.js",
        "/static/mock/picks.json",
        "/static/mock/compare.json",
        "/static/mock/plan.json",
        "/static/mock/platform_shelf.json",
        "/static/mock/relax.json",
        "/static/mock/message.json",
    ):
        r = tc.get(asset)
        assert r.status_code == 200, f"Failed to load {asset}"


def test_js_size_and_safety_invariants() -> None:
    """Verify app.js < 150 KB, no innerHTML, no localStorage, no cookies."""
    js_path = STATIC_DIR / "app.js"
    assert js_path.stat().st_size < 150 * 1024
    js_text = js_path.read_text(encoding="utf-8")
    assert "innerHTML" not in js_text
    assert "localStorage" not in js_text
    assert "document.cookie" not in js_text


def test_health_and_chat_smoke(monkeypatch) -> None:
    """Verify /health RSS < 512 MB and /chat returns valid PickCards JSON."""
    monkeypatch.setenv("GROQ_API_KEY", "")
    tc = TestClient(app)

    h = tc.get("/health")
    assert h.status_code == 200
    assert h.json()["rss_mb"] < 512.0

    c = tc.post("/chat", json={"message": "Hindi comedy movie"})
    assert c.status_code == 200
    body = c.json()
    assert body["layout"] == "PickCards"
    assert len(body["picks"]) >= 1
