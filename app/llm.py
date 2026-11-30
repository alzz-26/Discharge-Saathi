"""One small interface over the language model, so the provider can be swapped.

Gemini is used when GEMINI_API_KEY is set (free key from Google AI Studio), otherwise Claude when
ANTHROPIC_API_KEY is set. With neither, every caller falls back to the built-in rules engine.
"""
from __future__ import annotations

import os
import time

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


# Voice needs fast answers, so ask Gemini to think as little as possible. Model families take
# different settings; the first one the model accepts is remembered.
THINKING_VARIANTS = [{"thinkingLevel": "low"}, {"thinkingBudget": 0}, None]
_variant: dict = {"index": 0}
LAST: dict = {}


def _gemini(system: str, user: str, max_tokens: int, json_mode: bool) -> str | None:
    model = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
    timeout = float(os.getenv("AI_TIMEOUT_SECONDS", "20"))
    for i in range(_variant["index"], len(THINKING_VARIANTS)):
        gen: dict = {"maxOutputTokens": max_tokens + 1024, "temperature": 0.2}
        if json_mode:
            gen["responseMimeType"] = "application/json"
        if THINKING_VARIANTS[i] is not None:
            gen["thinkingConfig"] = THINKING_VARIANTS[i]
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": gen}
        t0 = time.time()
        try:
            resp = httpx.post(GEMINI_URL.format(model=model), json=body, timeout=timeout,
                              headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]})
        except httpx.TimeoutException:
            LAST.update(status="timeout", seconds=round(time.time() - t0, 1), variant=i)
            return None
        LAST.update(status=resp.status_code, seconds=round(time.time() - t0, 1), variant=i,
                    error=resp.text[:300] if resp.status_code >= 400 else "")
        if resp.status_code == 400 and "thinking" in resp.text.lower():
            continue  # this model does not take this thinking setting; try the next one
        if resp.status_code >= 400:
            print("Gemini error", resp.status_code, resp.text[:300])
            return None
        _variant["index"] = i
        data = resp.json()
        parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip() or None
    return None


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
