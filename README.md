# Discharge Saathi · डिस्चार्ज साथी

**Your hospital instructions, understood in your own language.**
A voice-first companion that turns an English hospital discharge summary into a spoken,
step-by-step recovery plan in Hindi or English, then lets the patient ask questions,
confirm understanding and report symptoms by voice.

Built for the **Scaler × Wispr Flow "India Runs on Voice" hackathon** · Theme: **Healthcare access**.

---

## Run it

```bash
docker compose up --build
```

Open **http://localhost:8000** in Chrome: a landing page, then **Talk to Saathi** (`/app`) for the voice app.
The app starts and works with **no API keys**: voice input falls back to the browser's speech recognition and
answers come from the built-in rules engine. English is the default; Hindi is one tap or one word away.

Optional keys go in a `.env` file (see [`.env.example`](.env.example)):

| Variable | What it turns on |
| --- | --- |
| `WISPR_API_KEY` | Speech-to-text through the **Wispr Flow API** (Hindi + English, with the patient's medicine names sent as dictionary context) |
| `GEMINI_API_KEY` | Gemini reads messy documents and answers free-form questions from the verified record (free key from Google AI Studio). Used first if both AI keys are set |
| `GEMINI_MODEL` | Defaults to `gemini-flash-lite-latest`, with automatic fallback to `gemini-3.5-flash-lite` and `gemini-3-flash-preview` when Google is overloaded |
| `ANTHROPIC_API_KEY` | Same job with Claude instead of Gemini |
| `CLAUDE_MODEL` | Defaults to `claude-opus-5-5` |

Without a key the UI shows "key not set" for that feature and keeps working.

## The 2-minute demo flow

1. **Open `/app`, tap Start, choose a language by voice.** "English" or "Hindi".
2. **Give it the discharge paper by voice or upload.** Say **"read it"** and read the paper aloud (Gemini/Claude
   turns the speech into the plan; needs an AI key), or upload a PDF/photo, or say **"sample"** for the fictional demo patient,
   Ramesh Kumar (62, gallbladder surgery). A printable sample PDF is at `/api/sample.pdf`.
3. **Confirm.** The app reads back what it found: 5 medicines, 4 clear. The 5th
   (*"Metoclopramide 10 mg – as directed"*) has no dose or timing, so it is **flagged and blocked**
   from the schedule until the hospital confirms. The patient says **"हाँ, सही है"**.
4. **Spoken explanation** of every medicine (dose, morning/afternoon/night, before/after food, days).
5. **Teach-back.** "आपकी अगली अस्पताल विज़िट कब है?" A wrong answer gets the date re-explained and asked again.
   Then "क्या आप तला हुआ खाना खा सकते हैं?"
6. **Daily companion.** Ask anything by voice:
   - "आज मुझे कौन सी दवाइयां लेनी हैं?" → today's verified schedule, with what's already taken
   - "मैंने सुबह की दवाई ले ली" → marks morning doses as taken
   - "मेरा अगला हॉस्पिटल विज़िट कब है?" / "क्या मैं टहल सकता हूँ?" / "मुझे क्या नहीं खाना चाहिए?"
7. **Check-in and escalation.** "मुझे बुखार आ रहा है" matches the hospital's own warning sign
   ("Fever above 101 F") → red alert, one-tap call to the hospital helpline and 108, family notified.
   "बुखार 99 है" → below the hospital's threshold → watch-and-recheck advice instead.

## How voice works

```
Patient speaks ──► Wispr Flow API (WAV 16 kHz via our server, key stays server-side)
                   └─ fallback: browser SpeechRecognition (hi-IN / en-IN)
             ──► intent + safety engine (deterministic) ──► optional Gemini/Claude answer from the verified record
             ──► spoken reply (browser speech synthesis, hi-IN / en-IN)
```

- The browser records audio, encodes **16 kHz mono WAV** and posts it to `/api/transcribe`; the server
  calls Wispr Flow's REST API with `language: ["hi","en"]` and the patient's medicine names as
  `dictionary_context`, so drug names are spelt correctly.
- Every screen can also be driven by **Wispr Flow desktop dictation**: put the cursor in the
  "dictate here with Wispr Flow" box and speak. The team built this project hands-free with Flow.

## Safety design

- **OCR extracts, the database stores, the LLM only explains.** Doses and timings come from the document
  and are confirmed by the patient or caregiver before they become an active schedule.
- **Ambiguity is never guessed.** A medicine with an unclear dose or timing is blocked from the schedule
  and the patient is told to confirm with the hospital.
- **AI output is checked against the source.** When Gemini or Claude reads a document, a medicine name or strength
  that does not literally appear in the document is flagged.
- **Escalation is deterministic.** Reported symptoms are matched against the hospital's *own* warning signs
  by rules, never by an LLM. Mild expected pain is logged; severe pain, chest pain, fever, jaundice,
  vomiting, pus and breathing trouble escalate.
- It does not diagnose and never changes a prescription.

## Project structure

```
app/
  main.py         FastAPI app: landing, sessions, upload, confirm, ask, check-in, teach-back, transcribe
  llm.py          One interface over Gemini or Claude (optional)
  extract.py      PDF text (PyMuPDF), OCR (Tesseract eng+hin), rule-based + optional LLM extraction
  assistant.py    Intents, Hindi/English answers, simplification, teach-back, safety agent
  wispr.py        Wispr Flow API proxy (warm-up + transcribe)
  sample_data.py  Fictional demo discharge summary
  static/         landing.html (home), index.html + app.js (flow + UI), voice.js (Wispr recording, browser STT/TTS), styles.css
docs/             Architecture, build prompt and team notes
```

## Tech

Python 3.11 · FastAPI · PyMuPDF · Tesseract OCR (English + Hindi) · Wispr Flow API · Gemini or Claude API
(optional) · Web Speech API · vanilla JS. Runs as one Docker container.

## Limits of this prototype

- State is in memory (restarting the server clears sessions). Production design uses PostgreSQL with
  encryption and consent records; see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).
- Spoken replies use the browser's voices; Odia, Tamil and Telugu need a TTS provider (planned).
- Caregiver alerts are simulated in the prototype.
- All demo data is fictional. Not a medical device.
