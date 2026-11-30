"""One small interface over the language model, so the provider can be swapped.

Gemini is used when GEMINI_API_KEY is set (free key from Google AI Studio), otherwise Claude when
ANTHROPIC_API_KEY is set. With neither, every caller falls back to the built-in rules engine.
"""
from __future__ import annotations

import os

import httpx

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def provider() -> str | None:
    if os.getenv("GEMINI_API_KEY"):
        return "gemini"
    if os.getenv("ANTHROPIC_API_KEY"):
        return "claude"
    return None


def provider_label() -> str:
    p = provider()
    if p == "gemini":
        return f"Gemini ({os.getenv('GEMINI_MODEL', 'gemini-flash-latest')})"
    if p == "claude":
        return f"Claude ({os.getenv('CLAUDE_MODEL', 'claude-opus-5-5')})"
    return ""


def _gemini(system: str, user: str, max_tokens: int, json_mode: bool) -> str | None:
    model = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
    body: dict = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.2},
    }
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    resp = httpx.post(GEMINI_URL.format(model=model), json=body, timeout=40,
                      headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]})
    if resp.status_code >= 400:
        print("Gemini error", resp.status_code, resp.text[:300])
        return None
    data = resp.json()
    parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts).strip() or None


def _claude(system: str, user: str, max_tokens: int) -> str | None:
    import anthropic

    client = anthropic.Anthropic()
    response = client.beta.messages.create(
        model=os.getenv("CLAUDE_MODEL", "claude-opus-5-5"),
        max_tokens=max_tokens,
        output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    if response.stop_reason == "refusal":
        return None
    return "".join(b.text for b in response.content if b.type == "text").strip() or None


def complete(system: str, user: str, max_tokens: int = 2000, json_mode: bool = False) -> str | None:
    """Return the model's text, or None if no provider is configured or the call fails."""
    try:
        p = provider()
        if p == "gemini":
            return _gemini(system, user, max_tokens, json_mode)
        if p == "claude":
            return _claude(system, user, max(max_tokens, 4000))
    except Exception as exc:  # noqa: BLE001 - callers fall back to rules
        print("LLM call failed:", exc)
    return None
