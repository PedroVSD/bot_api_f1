import asyncio

import pytest

from app.core.config import get_settings
from app.services import llm_service

GEMINI_REPLY = {
    "status": "completed",
    "steps": [
        {"type": "thought", "content": [{"type": "text", "text": "raciocínio"}]},
        {"type": "model_output", "content": [{"type": "text", "text": "Texto "}, {"type": "text", "text": "final"}]},
    ],
}


@pytest.fixture
def settings(monkeypatch):
    s = get_settings()
    for name, value in {
        "llm_provider": "gemini,ollama", "gemini_api_key": "g", "gemini_model": "gem",
        "ollama_api_key": "o", "ollama_model": "oll",
    }.items():
        monkeypatch.setattr(s, name, value)
    return s


def _fake_post(monkeypatch, gemini):
    async def post(url, headers, payload):
        if "interactions" in url:
            if isinstance(gemini, Exception):
                raise gemini
            return gemini
        return {"message": {"content": "do ollama"}}

    monkeypatch.setattr(llm_service, "_post", post)


def test_gemini_returns_only_final_text(settings, monkeypatch):
    _fake_post(monkeypatch, GEMINI_REPLY)
    assert asyncio.run(llm_service.enhance("x")) == ("Texto final", "gem")


@pytest.mark.parametrize("reply", [RuntimeError("429"), {"status": "incomplete", "steps": []}, {"steps": []}])
def test_falls_back_to_next_llm(settings, monkeypatch, reply):
    _fake_post(monkeypatch, reply)
    assert asyncio.run(llm_service.enhance("x")) == ("do ollama", "oll")


def test_returns_original_without_llm(settings, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", None)
    monkeypatch.setattr(settings, "llm_provider", "gemini,xpto")
    assert asyncio.run(llm_service.enhance("x")) == ("x", None)
