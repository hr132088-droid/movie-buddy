"""Phase 5 tests: bounded Groq agent (mocked planner/composer) and fallback behavior."""

from __future__ import annotations

import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.agent import run_agent, stream_chat_sections
from app.main import app
from app.schemas import ChatRequest, SessionContext


class _FakeRawResp:
    def __init__(self, completion):
        self._completion = completion
        self.headers = {"x-ratelimit-remaining-requests": "29"}

    def parse(self):
        return self._completion


class _FakeCompletions:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    @property
    def with_raw_response(self):
        outer = self

        class _Wrapper:
            def create(self, **kwargs):
                return _FakeRawResp(outer.create(**kwargs))

        return _Wrapper()


class _FakeGroq:
    def __init__(self, responses):
        self.chat = SimpleNamespace(completions=_FakeCompletions(responses))


def _make_choice(content: str = "", finish_reason: str = "stop", tool_calls=None):
    msg = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason=finish_reason)])


def test_parser_request_uses_at_most_one_llm_call() -> None:
    """Fast-path request skips planner (Call 1) and uses at most 1 LLM call."""
    composer_json = json.dumps({
        "why_by_id": {"m_456570": "Matches Hindi comedy vibe."},
        "follow_up_chips": ["Shorter", "Free only"],
        "spoken_summary": "Top pick: Hindi Medium (2017).",
    })
    fake = _FakeGroq([_make_choice(content=composer_json)])
    resp = run_agent(ChatRequest(message="Hindi comedy movie"), client=fake)  # type: ignore[arg-type]
    assert resp.metadata.llm_calls == 1
    assert resp.metadata.source == "llm"
    assert len(resp.picks) >= 1


def test_complex_request_uses_at_most_two_llm_calls() -> None:
    """Complex request uses 1 planner call + 1 composer call (<= 2 total)."""
    tc = SimpleNamespace(
        function=SimpleNamespace(
            name="search_titles",
            arguments=json.dumps({"query": "light friendship movie", "filters": {"intensity": "Light"}}),
        )
    )
    planner_resp = _make_choice(tool_calls=[tc])
    composer_resp = _make_choice(content=json.dumps({
        "why_by_id": {},
        "follow_up_chips": ["Free only"],
        "spoken_summary": "Here are light friendship picks.",
    }))
    fake = _FakeGroq([planner_resp, composer_resp])
    resp = run_agent(
        ChatRequest(message="something light about friendship when bored with friends"),
        client=fake,  # type: ignore[arg-type]
    )
    assert resp.metadata.llm_calls == 2
    assert resp.metadata.source == "llm"


def test_fallbacks_for_invalid_json_length_429_and_missing_key(monkeypatch) -> None:
    """Invalid JSON, finish_reason='length', 429, and missing key all trigger fallback."""
    # 1. Invalid JSON
    fake_bad_json = _FakeGroq([_make_choice(content="not-valid-json{")])
    r1 = run_agent(ChatRequest(message="Hindi comedy movie"), client=fake_bad_json)  # type: ignore[arg-type]
    assert r1.metadata.source == "fallback"
    assert r1.metadata.llm_calls <= 1
    assert len(r1.picks) >= 1

    # 2. finish_reason == "length"
    fake_len = _FakeGroq([_make_choice(content='{"why_by_id":', finish_reason="length")])
    r2 = run_agent(ChatRequest(message="Hindi comedy movie"), client=fake_len)  # type: ignore[arg-type]
    assert r2.metadata.source == "fallback"
    assert r2.metadata.finish_reason == "length"

    # 3. 429 rate limit
    fake_429 = _FakeGroq([RuntimeError("Error code: 429 - rate limit exceeded")])
    r3 = run_agent(ChatRequest(message="Hindi comedy movie"), client=fake_429)  # type: ignore[arg-type]
    assert r3.metadata.source == "fallback"
    assert len(r3.picks) >= 1

    # 4. Missing GROQ_API_KEY
    monkeypatch.setenv("GROQ_API_KEY", "")
    r4 = run_agent(ChatRequest(message="Hindi comedy movie"), client=None)
    assert r4.metadata.source == "fallback"
    assert r4.metadata.llm_calls == 0
    assert len(r4.picks) >= 1


def test_stream_sections_and_post_chat_endpoint(monkeypatch) -> None:
    """Verify progressive section generator and POST /chat endpoint."""
    monkeypatch.setenv("GROQ_API_KEY", "")
    sections = list(stream_chat_sections(ChatRequest(message="Hindi comedy movie")))
    assert sections[0]["section"] == "vibe_chips"
    assert any(s["section"] == "pick" for s in sections)
    assert sections[-1]["section"] == "footer"

    tc = TestClient(app)
    res = tc.post("/chat", json={"message": "Hindi comedy movie", "context": SessionContext().model_dump()})
    assert res.status_code == 200
    body = res.json()
    assert body["layout"] == "PickCards"
    assert len(body["picks"]) >= 1
