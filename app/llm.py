"""One small interface over the language model, so the provider can be swapped.

Gemini is used when GEMINI_API_KEY is set (free key from Google AI Studio), otherwise Claude when
ANTHROPIC_API_KEY is set. With neither, every caller falls back to the built-in rules engine.
"""
from __future__ import annotations

import os
import threading
import time

import httpx

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def provider() -> str | None:
    if os.getenv("GEMINI_API_KEY"):
        return "gemini"
    if os.getenv("ANTHROPIC_API_KEY"):
        return "claude"
    return None


DEFAULT_GEMINI = "gemini-flash-lite-latest"
# Measured on the free tier (30 Nov 2026): flash-lite-latest ~1 s, 3.5-flash-lite ~1.5 s,
# 3-flash-preview ~1.7 s; gemini-flash-latest was overloaded (503 / 20 s timeouts).
GEMINI_FALLBACKS = ["gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-3-flash-preview"]


def gemini_models() -> list[str]:
    first = os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI
    return [first] + [m for m in GEMINI_FALLBACKS if m != first]


def provider_label() -> str:
    p = provider()
    if p == "gemini":
        return f"Gemini ({LAST.get('model') or gemini_models()[0]})"
    if p == "claude":
        return f"Claude ({os.getenv('CLAUDE_MODEL', 'claude-opus-5-5')})"
    return ""


# Voice needs fast answers, so ask Gemini to think as little as possible. Model families take
# different settings; the first one a model accepts is remembered per model.
THINKING_VARIANTS = [{"thinkingLevel": "low"}, {"thinkingBudget": 0}, None]
_variant: dict = {}
LAST: dict = {}
_local = threading.local()  # per-request report of what the AI did, shown to the user


def reset_report() -> None:
    _local.report = None


def call_report() -> dict | None:
    """After complete(): {"status": "ok" | "fallback_ok" | "all_busy" | "error", "attempts": [...]}."""
    return getattr(_local, "report", None)


def _note(model: str, status, seconds: float) -> None:
    rep = getattr(_local, "report", None)
    if rep is not None:
        rep["attempts"].append({"model": model, "status": status, "seconds": seconds})


def _gemini_once(model: str, system: str, user: str, max_tokens: int, json_mode: bool) -> tuple[str | None, bool]:
    """Return (text, try_another_model)."""
    timeout = float(os.getenv("AI_TIMEOUT_SECONDS", "8"))
    for i in range(_variant.get(model, 0), len(THINKING_VARIANTS)):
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
            LAST.update(model=model, status="timeout", seconds=round(time.time() - t0, 1), variant=i, error="")
            _note(model, "timeout", LAST["seconds"])
            return None, True
        LAST.update(model=model, status=resp.status_code, seconds=round(time.time() - t0, 1), variant=i,
                    error=resp.text[:300] if resp.status_code >= 400 else "")
        _note(model, resp.status_code, LAST["seconds"])
        if resp.status_code == 400 and "thinking" in resp.text.lower():
            continue  # this model does not take this thinking setting; try the next one
        if resp.status_code in (404, 429, 500, 503):
            return None, True  # retired, rate-limited or overloaded: try the next model
        if resp.status_code >= 400:
            print("Gemini error", resp.status_code, resp.text[:300])
            return None, False
        _variant[model] = i
        data = resp.json()
        parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip() or None, False
    return None, True


_good: dict = {}


def _gemini(system: str, user: str, max_tokens: int, json_mode: bool) -> str | None:
    # Start with whichever model answered last, so one slow model doesn't delay every question.
    models = gemini_models()
    if _good.get("model") in models:
        models = [_good["model"]] + [m for m in models if m != _good["model"]]
    for model in models:
        text, retry = _gemini_once(model, system, user, max_tokens, json_mode)
        if text:
            _good["model"] = model
            return text
        if not retry:
            return None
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
    p = provider()
    if not p:
        return None
    report = {"status": "error", "attempts": [], "provider": p}
    _local.report = report
    text = None
    try:
        if p == "gemini":
            text = _gemini(system, user, max_tokens, json_mode)
        else:
            text = _claude(system, user, max(max_tokens, 4000))
    except Exception as exc:  # noqa: BLE001 - callers fall back to rules
        print("LLM call failed:", exc)
    attempts = report["attempts"]
    busy = lambda a: a["status"] in ("timeout", 429, 500, 503, 404)  # noqa: E731
    if text:
        report["status"] = "fallback_ok" if any(busy(a) for a in attempts) else "ok"
    elif attempts and all(busy(a) for a in attempts):
        report["status"] = "all_busy"
    report["model"] = next((a["model"] for a in reversed(attempts) if a["status"] == 200), None)
    return text
