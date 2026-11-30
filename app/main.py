"""Discharge Saathi - FastAPI server.

Serves the voice-first web app and a small JSON API. State is kept in memory per session
(a prototype choice; the production design uses PostgreSQL - see docs/ARCHITECTURE.md).
"""
from __future__ import annotations

import os
import re
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import assistant, llm, wispr
from .extract import extract_text, looks_like_lab_report, parse_record, parse_spoken
from .sample_data import SAMPLES

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Discharge Saathi")
SESSIONS: dict[str, dict] = {}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _session(sid: str) -> dict:
    s = SESSIONS.get(sid)
    if not s:
        raise HTTPException(404, "Session not found. Please reload the page.")
    return s


def _record(s: dict) -> dict:
    if not s.get("record"):
        raise HTTPException(400, "Upload a discharge document first.")
    return s["record"]


def _public_state(s: dict) -> dict:
    rec = s.get("record")
    return {
        "id": s["id"], "lang": s["lang"], "stage": s["stage"],
        "record": {k: v for k, v in rec.items() if k != "source_text"} if rec else None,
        "taken": s["taken"], "checkins": s["checkins"], "alerts": s["alerts"],
        "conversation": s["conversation"][-30:], "teachback": s["teachback"],
    }


class LangIn(BaseModel):
    lang: str


class TextIn(BaseModel):
    text: str


class ConfirmIn(BaseModel):
    medicine_ids: list[str]


class TeachIn(BaseModel):
    key: str
    text: str


class AudioIn(BaseModel):
    audio_b64: str
    lang: str = "hi"
    session_id: str | None = None


# ---------------------------------------------------------------- config & sessions
@app.on_event("startup")
async def _startup() -> None:
    await wispr.warmup()


@app.get("/api/config")
def config() -> dict:
    return {
        "wispr_enabled": wispr.wispr_enabled(),
        "ai_enabled": bool(llm.provider()),
        "ai_provider": llm.provider_label(),
        "voice_engine": "Wispr Flow API" if wispr.wispr_enabled() else "Browser speech recognition",
    }


@app.get("/api/ai-check")
def ai_check(model: str = "") -> dict:
    """Small live test of the AI provider (no secrets returned). ?model= tries another Gemini model."""
    import time as _t

    old = os.environ.get("GEMINI_MODEL")
    if model and re.fullmatch(r"[a-z0-9.\-]{3,60}", model):
        os.environ["GEMINI_MODEL"] = model
    try:
        t0 = _t.time()
        text = llm.complete("Reply with one word.", "Say OK.", max_tokens=20)
        return {"provider": llm.provider_label(), "ok": bool(text), "reply": text,
                "seconds": round(_t.time() - t0, 1), "last": dict(llm.LAST)}
    finally:
        if model:
            if old is None:
                os.environ.pop("GEMINI_MODEL", None)
            else:
                os.environ["GEMINI_MODEL"] = old


@app.post("/api/session")
def new_session() -> dict:
    sid = uuid.uuid4().hex[:10]
    SESSIONS[sid] = {"id": sid, "lang": "en", "stage": "language", "record": None, "taken": {},
                     "checkins": [], "alerts": [], "conversation": [], "teachback": {}}
    return _public_state(SESSIONS[sid])


@app.get("/api/session/{sid}")
def get_session(sid: str) -> dict:
    return _public_state(_session(sid))


@app.post("/api/session/{sid}/language")
def set_language(sid: str, body: LangIn) -> dict:
    s = _session(sid)
    s["lang"] = "en" if body.lang.startswith("en") else "hi"
    s["stage"] = "document"
    return _public_state(s)


# ---------------------------------------------------------------- documents
def _load_record(s: dict, text: str, method: str, record: dict | None = None) -> dict:
    if record is None and looks_like_lab_report(text):
        # A blood-test report has results, not instructions: say so instead of "no medicines".
        raise HTTPException(422, "LAB_REPORT")
    record = record or parse_record(text)
    if not record["medicines"]:
        # Never show an empty confirm screen: tell the patient what to do instead.
        raise HTTPException(422, "NO_MEDICINES")
    record["text_method"] = method
    s["record"] = record
    s["stage"] = "confirm"
    s["taken"] = {}
    return _public_state(s)


@app.post("/api/session/{sid}/document")
async def upload_document(sid: str, file: UploadFile = File(...)) -> dict:
    s = _session(sid)
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(413, "File is too large (max 15 MB).")
    try:
        text, method = extract_text(file.filename or "", data)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if len(text.strip()) < 30:
        raise HTTPException(422, "I could not read this document clearly. Please upload a clearer photo.")
    return _load_record(s, text, method)


@app.post("/api/session/{sid}/dictate")
def dictate(sid: str, body: TextIn) -> dict:
    """"Read it to me": the caregiver reads the discharge paper aloud; the AI structures the speech."""
    s = _session(sid)
    text = body.text.strip()
    if len(text) < 15:
        raise HTTPException(400, "Please read out the medicines, their doses and timings.")
    if not llm.provider():
        raise HTTPException(503, "Reading spoken instructions needs the AI key (GEMINI_API_KEY). "
                                 "Please upload a photo or PDF instead, or use the sample.")
    llm.reset_report()
    record = parse_spoken(text)
    report = llm.call_report() or {}
    if not record and report.get("status") == "all_busy":
        raise HTTPException(503, "All AI models are busy right now. Please try again in a few minutes, "
                                 "or upload a photo of the paper, or use the sample.")
    if not record:
        raise HTTPException(422, "I could not find any medicines in what you said. Please try again, "
                                 "one medicine at a time: name, dose, when, and for how many days.")
    state = _load_record(s, text, "dictation", record)
    state["ai"] = report
    return state


def _sample(n: int) -> dict:
    if n not in SAMPLES:
        raise HTTPException(404, "No such sample.")
    return SAMPLES[n]


def _sample_pdf_bytes(n: int) -> bytes:
    import fitz

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_textbox(fitz.Rect(50, 45, 545, 800), _sample(n)["text"], fontsize=10, fontname="helv")
    return doc.tobytes()


def _sample_photo_bytes(n: int) -> bytes:
    """Render the sample like a slightly tilted, grainy phone photo, so OCR has real work to do."""
    import io
    import random

    import fitz
    from PIL import Image, ImageFilter

    page = fitz.open(stream=_sample_pdf_bytes(n), filetype="pdf")[0]
    img = Image.open(io.BytesIO(page.get_pixmap(dpi=170).tobytes("png"))).convert("RGB")
    img = img.rotate(1.2, expand=True, fillcolor=(236, 230, 216)).filter(ImageFilter.GaussianBlur(0.6))
    px = img.load()
    rnd = random.Random(n)
    for _ in range(img.width * img.height // 40):
        x, y = rnd.randrange(img.width), rnd.randrange(img.height)
        v = rnd.randint(-28, 28)
        r, g, b = px[x, y]
        px[x, y] = (max(0, min(255, r + v)), max(0, min(255, g + v)), max(0, min(255, b + v)))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=80)
    return out.getvalue()


@app.get("/api/samples")
def list_samples() -> list[dict]:
    return [{"n": n, "title": v["title"], "patient": v["patient"], "kind": v["kind"], "note": v["note"],
             "file": f"/api/sample/{n}.{'jpg' if v['kind'] == 'photo' else 'pdf'}"} for n, v in SAMPLES.items()]


@app.post("/api/session/{sid}/sample")
def use_sample(sid: str, n: int = 1) -> dict:
    smp = _sample(n)
    if smp["kind"] == "photo":
        # Run the photo through the same OCR path as a real upload (falls back to text if OCR is absent).
        try:
            text, method = extract_text("sample.jpg", _sample_photo_bytes(n))
            if len(text.strip()) > 30:
                return _load_record(_session(sid), text, f"sample photo → {method}")
        except (ValueError, OSError, RuntimeError):
            pass
    return _load_record(_session(sid), smp["text"], f"sample {n}")


@app.get("/api/sample.pdf")
def sample_pdf() -> Response:
    return sample_file(1, "pdf")


@app.get("/api/sample/{n}.{ext}")
def sample_file(n: int, ext: str) -> Response:
    """Downloadable fictional documents, so the upload flow can be demoed for real."""
    if ext == "pdf":
        return Response(_sample_pdf_bytes(n), media_type="application/pdf",
                        headers={"Content-Disposition": f"inline; filename=sample-{n}-discharge.pdf"})
    if ext in ("jpg", "jpeg"):
        return Response(_sample_photo_bytes(n), media_type="image/jpeg",
                        headers={"Content-Disposition": f"inline; filename=sample-{n}-photo.jpg"})
    raise HTTPException(404, "Use .pdf or .jpg")


@app.post("/api/session/{sid}/confirm")
def confirm(sid: str, body: ConfirmIn) -> dict:
    """Patient/caregiver confirms extracted medicines. Unclear ones can never become active."""
    s = _session(sid)
    rec = _record(s)
    for m in rec["medicines"]:
        blocked = any(f in m["flags"] for f in ("timing unclear", "dose unclear"))
        m["verified"] = m["id"] in body.medicine_ids and not blocked
    s["stage"] = "explain"
    return _public_state(s)


@app.get("/api/session/{sid}/explain")
def explain(sid: str) -> dict:
    s = _session(sid)
    text = assistant.explain_plan(_record(s), s["lang"])
    s["conversation"].append({"role": "assistant", "text": text, "at": _now()})
    s["stage"] = "teachback"
    return {"reply": text, "state": _public_state(s)}


# ---------------------------------------------------------------- conversation
def _log_safety(s: dict, text: str, safety: dict) -> None:
    s["checkins"].append({"at": _now(), "said": text, "level": safety["level"]})
    if safety["level"] == "urgent":
        s["alerts"].append({"at": _now(), "said": text, "matched": safety["matched"],
                            "to": "Family caregiver + hospital helpline (simulated)"})


@app.post("/api/session/{sid}/ask")
def ask(sid: str, body: TextIn) -> dict:
    s = _session(sid)
    rec = _record(s)
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "I did not hear anything.")
    s["conversation"].append({"role": "patient", "text": text, "at": _now()})
    llm.reset_report()
    result = assistant.respond(rec, text, s["lang"], s["taken"])
    result["ai"] = llm.call_report()
    if result.get("safety"):
        _log_safety(s, text, result["safety"])
    s["conversation"].append({"role": "assistant", "text": result["reply"], "at": _now()})
    return {**result, "state": _public_state(s)}


@app.post("/api/session/{sid}/checkin")
def checkin(sid: str, body: TextIn) -> dict:
    s = _session(sid)
    rec = _record(s)
    text = body.text.strip()
    s["conversation"].append({"role": "patient", "text": text, "at": _now()})
    safety = assistant.check_symptoms(rec, text, s["lang"])
    if safety["level"] == "ok":
        intent = assistant.detect_intent(text)
        msg = ("यह सुनकर अच्छा लगा! आराम कीजिए और दवाइयां समय पर लीजिए।" if s["lang"] == "hi"
               else "Glad to hear that! Rest and take your medicines on time.") if intent == "feeling_ok" else (
            "धन्यवाद, मैंने दर्ज कर लिया।" if s["lang"] == "hi" else "Thank you, I have noted that.")
        safety = {**safety, "message": msg}
    _log_safety(s, text, safety)
    s["conversation"].append({"role": "assistant", "text": safety["message"], "at": _now()})
    return {"reply": safety["message"], "safety": safety, "state": _public_state(s)}


@app.get("/api/session/{sid}/teachback/{index}")
def teachback_question(sid: str, index: int) -> dict:
    s = _session(sid)
    if index >= len(assistant.TEACHBACK):
        s["stage"] = "daily"
        return {"done": True, "state": _public_state(s)}
    q = assistant.TEACHBACK[index]
    s["conversation"].append({"role": "assistant", "text": q[s["lang"]], "at": _now()})
    return {"done": False, "key": q["key"], "question": q[s["lang"]]}


@app.post("/api/session/{sid}/teachback")
def teachback_answer(sid: str, body: TeachIn) -> dict:
    s = _session(sid)
    rec = _record(s)
    s["conversation"].append({"role": "patient", "text": body.text, "at": _now()})
    ok = assistant.check_teachback(rec, body.key, body.text)
    s["teachback"].setdefault(body.key, []).append(ok)
    reply = assistant.teachback_feedback(rec, body.key, ok, s["lang"])
    s["conversation"].append({"role": "assistant", "text": reply, "at": _now()})
    return {"ok": ok, "reply": reply, "state": _public_state(s)}


# ---------------------------------------------------------------- voice
@app.post("/api/transcribe")
async def transcribe(body: AudioIn) -> dict:
    dictionary: list[str] = []
    if body.session_id and body.session_id in SESSIONS and SESSIONS[body.session_id].get("record"):
        dictionary = [m["name"] for m in SESSIONS[body.session_id]["record"]["medicines"]]
    languages = ["en"] if body.lang == "en" else ["hi", "en"]
    try:
        return await wispr.transcribe(body.audio_b64, languages, dictionary)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


# ---------------------------------------------------------------- static app
@app.get("/")
def landing() -> FileResponse:
    return FileResponse(STATIC / "landing.html")


@app.get("/app")
def app_page() -> FileResponse:
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
