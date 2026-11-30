"""Server-side proxy to the Wispr Flow speech-to-text API.

The browser records 16 kHz mono WAV, base64-encodes it and posts it here. The Wispr API key
never reaches the browser. Docs: https://api-docs.wisprflow.ai/
"""
from __future__ import annotations

import os

import httpx

WISPR_URL = os.getenv("WISPR_API_URL", "https://platform-api.wisprflow.ai/api/v1/dash/api")
WISPR_WARMUP_URL = os.getenv("WISPR_WARMUP_URL", "https://platform-api.wisprflow.ai/api/v1/dash/warmup_dash")

_client: httpx.AsyncClient | None = None


def wispr_enabled() -> bool:
    return bool(os.getenv("WISPR_API_KEY"))


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=30)
    return _client


async def warmup() -> None:
    """Open the connection early so the first transcription is fast (recommended by Wispr)."""
    if not wispr_enabled():
        return
    try:
        await _http().get(WISPR_WARMUP_URL)
    except httpx.HTTPError:
        pass


async def transcribe(audio_b64: str, languages: list[str], dictionary: list[str]) -> dict:
    """Return {"text", "detected_language", "ms"} or raise RuntimeError with a readable message."""
    if not wispr_enabled():
        raise RuntimeError("Wispr Flow key not set")
    body = {
        "audio": audio_b64,
        "language": languages,
        "context": {
            "app": {"name": "Discharge Saathi", "type": "ai"},
            # Medicine names from the patient's own prescription help Flow spell them correctly.
            "dictionary_context": dictionary[:50],
        },
        "properties": {},
    }
    headers = {"Authorization": f"Bearer {os.environ['WISPR_API_KEY']}", "Content-Type": "application/json"}
    try:
        resp = await _http().post(WISPR_URL, json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Could not reach Wispr Flow: {exc}") from exc
    if resp.status_code == 401:
        raise RuntimeError("Wispr Flow rejected the API key")
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except ValueError:
            detail = resp.text
        raise RuntimeError(f"Wispr Flow error {resp.status_code}: {detail}")
    data = resp.json()
    return {"text": data.get("text", ""), "detected_language": data.get("detected_language", ""),
            "ms": data.get("total_time")}
