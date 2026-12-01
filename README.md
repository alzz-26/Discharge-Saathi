# Discharge Saathi · डिस्चार्ज साथी

**Your hospital instructions, understood in your own language.**
A voice-first companion that turns an English hospital discharge summary into a spoken,
step-by-step recovery plan in Hindi or English, then lets the patient ask questions,
confirm understanding and report symptoms by voice.

Built for the **Scaler × Wispr Flow "India Runs on Voice" hackathon** · Theme: **Healthcare access**.

### 🔗 Live demo: **https://discharge-saathi.onrender.com**
Open it in **Chrome** and allow the microphone. The free server sleeps when idle, so the first load can take up to a minute.

> Demo Video: **https://youtu.be/nxDxkMI1X1I**

---

## 1. The story

Ramesh Kumar, 62, goes home to Bhubaneswar after gallbladder surgery *(illustrative)*. In his hand is a two-page
discharge summary in English: five medicines with different timings, "low-fat diet", "keep the dressing dry",
"review in OPD on 05-12-2026", and a list of warning signs. Ramesh thinks in Hindi. His son works in another city.

On his first morning at home he doesn't know which tablet goes before breakfast, whether he can eat a paratha,
or whether the fever he feels that evening is serious. He calls the ward, guesses, or waits.

This happens at every discharge in India:
- Only **10.6%** of Indians speak English at all (Census 2011), yet discharge papers are almost always in English.
- **149 million** Indians are 60+ (2022), rising to **347 million** by 2050 (UNFPA India Ageing Report 2023). They are the
  most frequent inpatients and the least likely to read small English print.
- **12.69 crore** hospital admissions had been authorised under PM-JAY by 30 June 2026. Every one ends in a discharge.

The result is missed or doubled doses, broken diet rules, forgotten follow-ups and warning signs that nobody recognised.

## 2. The solution

### Existing solutions
| What exists | Where it falls short |
| --- | --- |
| Printed discharge summary | English and medical jargon; nobody checks it was understood |
| Nurse explains at the discharge desk | Rushed, once, and forgotten by the next morning |
| Medicine-reminder apps | Typed setup, English menus, generic reminders, nothing about diet, wound care or warning signs |
| Health chatbots | Text-based, generic medical answers, not tied to *this* patient's papers; can hallucinate doses |
| Calling the hospital | Busy lines, repeat calls, and the patient often can't say what's written |

### Our solution
Discharge Saathi turns the patient's own discharge paper into a **spoken conversation**:

1. **Choose a language by voice.** English or Hindi.
2. **Give it the paper.** Upload a photo or PDF, or **read it aloud** ("Read it to me"). OCR and AI build a structured plan.
3. **Confirm.** It reads back what it found. Anything unclear (e.g. "Metoclopramide 10 mg – as directed") is **flagged and
   kept out of the schedule** until the hospital confirms it.
4. **Listen.** Every medicine explained: dose, morning/afternoon/night, before/after food, how many days.
5. **Teach-back.** "When is your next visit?" A wrong answer gets re-explained.
6. **Ask anything, every day.** "Which medicines today?", "I took my morning tablets", "Can I drink tea with my tablets?"
7. **Check in.** "I have a fever" is matched against the hospital's own warning signs: one-tap call to the hospital or 108,
   and the family is alerted. "My fever is 99" (below the document's limit) gets watch-and-recheck advice instead.

### How it's different
| | Typical apps | Discharge Saathi |
| --- | --- | --- |
| Input | Typing, menus | **Voice first**, even for setup ("Read it to me") |
| Source of truth | Generic knowledge | **This patient's verified discharge paper** |
| Language | English | **English and Hindi**, switchable mid-conversation |
| Understanding | Assumed | **Checked by voice teach-back** |
| Unclear prescriptions | Guessed | **Flagged and blocked** until the hospital confirms |
| Emergencies | Generic advice or LLM guesses | **Deterministic rules** against the hospital's own warning signs |
| AI answers | Free-form | **Grounded only in the verified record**; never changes a dose or diagnoses |

## 3. Setup (local)

### With Docker (recommended)
```bash
git clone https://github.com/alzz-26/Discharge-Saathi.git
cd Discharge-Saathi
docker compose up --build
```
Open **http://localhost:8000** in Chrome. No keys are needed: voice uses the browser's speech recognition and answers come
from the built-in rules engine.

### Without Docker
Requires Python 3.11+ (and [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) only if you want to upload photos).
```bash
python -m venv .venv
.venv/Scripts/activate        # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

### Optional keys
Copy [`.env.example`](.env.example) to `.env` (Docker picks it up), or set them in your host's environment settings.

| Variable | Turns on |
| --- | --- |
| `GEMINI_API_KEY` | AI reading of messy documents, "Read it to me", and answers to open questions. Free key: [Google AI Studio](https://aistudio.google.com/apikey) |
| `GEMINI_MODEL` | Optional. Defaults to `gemini-flash-lite-latest`, with automatic fallback to `gemini-3.5-flash-lite` and `gemini-3-flash-preview` |
| `ANTHROPIC_API_KEY` / `CLAUDE_MODEL` | Same AI features with Claude instead of Gemini (Gemini is used if both are set) |
| `WISPR_API_KEY` | Speech-to-text through the **Wispr Flow API** ([platform.wisprflow.ai](https://platform.wisprflow.ai), access on request) |

Missing keys never stop the app; the badges at the top of `/app` show what's active.

## 4. Runbook: how to test each part

Use the live link or `http://localhost:8000`. Every voice step can also be typed, or dictated with **Wispr Flow** into the box under the mic.

| Component | How to test | Expected |
| --- | --- | --- |
| **Landing page** `/` | Use the top menu; shrink the window to phone width | Sections scroll into view; menu collapses to ☰ |
| **Voice app** `/app` | Tap **Start**, say **"English"** | Greets you, moves to the Document step |
| **Sample 1: surgery (PDF)** | Tap **Sample 1** or say **"sample 1"** | Ramesh Kumar, 62; 5 medicines, Metoclopramide "as directed" flagged and locked |
| **Sample 2: heart card (PDF)** | **Sample 2** / "sample 2" | Sunita Devi, 58; doctor abbreviations (OD, HS, 1-0-1, SOS) understood; Sorbitrate listed as "only if chest pain" |
| **Sample 3: photo (OCR)** | **Sample 3** / "sample 3" | Mohammed Irfan, 47; a tilted, grainy phone photo read by OCR; insulin "as advised" flagged and locked |
| **Real upload** | Download any sample with its **file** link (`/api/sample/{1,2,3}.pdf` or `.jpg`), then **📄 Upload document** | Same result as the sample button |
| **No medicines found** | Upload any file without a medicine list | Stays on the Document step: "I couldn't find any medicines… try a clearer photo, read it aloud, or a sample" |
| **"No" at confirm** | Say **"no"** or tap **✗ No, try another document** | Explains how to untick one medicine, or goes back to the Document step |
| **Read it to me** | **🎙 Read it to me**, say *"Pantoprazole 40 mg one tablet before breakfast 14 days"*, then **"done"** | Plan built from speech (needs an AI key) |
| **Confirm + explanation** | Say **"yes, correct"** | Each medicine explained aloud |
| **Teach-back** | Answer "4th December" (wrong), then "Saturday 5th December"; then "No" to fried food | Re-explains, then "Exactly right!" |
| **Daily Q&A** | "Which medicines do I take today?", "When is my next visit?", "Can I go for a walk?" | Answers from the verified record |
| **Dose tracking** | "I took my morning medicines" | ✅ on morning doses in the schedule |
| **AI answers** | "Is it okay to drink tea with my tablets?" | Gemini answers from the record, or says it isn't covered |
| **Check-in / safety** | **🩺 Daily check-in**: "I have a fever" / "My fever is 99" / "mild pain near stitches" / "chest pain" | Red alert / watch advice / noted / red alert |
| **Hindi** | Tap **हिंदी**, ask "मेरा अगला हॉस्पिटल विज़िट कब है?" | Spoken Hindi answer |
| **Step navigation** | Click a completed step (e.g. Confirm) | Goes back to that step; future steps stay locked |
| **AI health** | Open `/api/ai-check` | `{"ok": true, "provider": "Gemini (...)", "seconds": ...}` |
| **Config** | Open `/api/config` | Which voice engine and AI are active |

Main API endpoints (all JSON): `POST /api/session`, `POST /api/session/{id}/language`, `GET /api/samples`, `POST /api/session/{id}/sample?n=1|2|3`,
`POST /api/session/{id}/document` (file), `POST /api/session/{id}/dictate`, `POST /api/session/{id}/confirm`,
`GET /api/session/{id}/explain`, `GET|POST /api/session/{id}/teachback`, `POST /api/session/{id}/ask`,
`POST /api/session/{id}/checkin`, `POST /api/transcribe` (Wispr Flow).

## 5. Tech stack

| Layer | Technology |
| --- | --- |
| Frontend | HTML, CSS and vanilla JavaScript (no build step); light "Bharat bold" design; Baloo 2, Inter, Noto Sans Devanagari |
| Voice in | **Wispr Flow API** (16 kHz WAV recorded in the browser, sent through our server with the patient's medicine names as dictionary context); browser Web Speech API as fallback |
| Voice out | Browser speech synthesis (hi-IN / en-IN) |
| Backend | Python 3.11, FastAPI, Uvicorn |
| Documents | PyMuPDF (PDF text), Tesseract OCR (English + Hindi) for photos and scanned PDFs |
| Understanding | Rule-based extraction and intent engine; **Gemini** (or Claude) for messy documents, spoken setup and open questions, with source checks and multi-model fallback |
| Safety | Deterministic warning-sign matcher (never an LLM) |
| Packaging | Docker, Docker Compose (one container) |
| Deployment | **Render** web service (Docker runtime, Singapore region, free plan), auto-deploys on push to `main`; HTTPS for microphone access |

```
app/
  main.py         FastAPI routes: landing, sessions, upload, dictate, confirm, ask, check-in, teach-back, transcribe
  extract.py      PDF text, OCR, rule-based and AI extraction, source verification
  assistant.py    Intents, English/Hindi answers, simplification, teach-back, safety engine
  llm.py          Gemini or Claude, with model fallback and per-request status
  wispr.py        Wispr Flow API proxy
  sample_data.py  Three fictional demo documents (surgery PDF, heart card PDF, clinic photo)
  static/         landing.html, index.html, app.js, voice.js, styles.css
docs/ARCHITECTURE.md   Architecture, data model, dependencies
```

## 6. Errors we hit (and fixes)

| Problem | Cause | Fix |
| --- | --- | --- |
| Mic doesn't work | Browsers only allow the microphone on HTTPS or localhost; Firefox has no speech recognition | Use Chrome; allow the mic; the live site is HTTPS. The type/Wispr Flow box works everywhere |
| First load takes ~1 minute | Render's free plan sleeps after 15 minutes idle | Open the site once before demoing. The app shows "Waking up the server…" |
| Gemini answers took 20–35 s | `gemini-flash-latest` was overloaded on the free tier | Default switched to `gemini-flash-lite-latest` (~1 s), low-thinking mode, 8 s limit per model |
| Gemini `404: model no longer available` | `gemini-2.5-flash` and `-lite` are retired for new keys | Removed from the list; automatic fallback across three current models |
| Gemini `503: high demand` | Free-tier load spikes | Next model is tried automatically; the user sees "model busy, trying another…" or "all models busy, try again in a few minutes" |
| `Bind for 0.0.0.0:8000 failed: port is already allocated` | Another program uses port 8000 | Stop it, or change the left side of `ports` in `docker-compose.yml` (e.g. `"8080:8000"`) |
| Wispr Flow key not available | Wispr's API is by approved access only | Browser speech recognition fallback; Wispr Flow desktop dictation into the text box |
| Hindi replies read in an English accent | No Hindi voice installed in the browser/OS | Use Chrome (ships Google हिन्दी voice) or install a Hindi voice in OS settings |
| Blurry photo finds no medicines | OCR can't read it | The app says no medicines were found and asks for a clearer photo, reading aloud, or a sample; with an AI key, Gemini reads messier text |
| Empty confirm screen ("0 medicines") | A document with no medicine list reached the confirm step | Fixed: the server rejects it and the app explains what to do |
| Start did nothing on a cold server | Buttons were wired only after config loaded | Fixed: buttons work immediately and a session is always created |

## 7. Future scope

- **More languages:** Odia, Tamil, Telugu, Bengali, Marathi, with Indic speech providers (Bhashini, Sarvam) behind the same interface.
- **Hospital dashboard:** generate the discharge summary directly, print a QR code for the patient, see teach-back results and alerts.
- **Real caregiver accounts:** consent-based access, WhatsApp/SMS alerts instead of the simulated ones.
- **Reminders by phone call** for feature-phone users, and WhatsApp voice notes as an input channel.
- **Persistent, encrypted records** (PostgreSQL) with DPDP Act consent, audit logs and data retention rules.
- **Clinical review:** validate the simplification and escalation rules with doctors; pilot with 1–2 hospitals in Odisha
  and measure teach-back pass rate, dose adherence, follow-up attendance and repeat calls.
- **Offline mode:** keep the confirmed plan on the phone for patients with poor connectivity.

---
*Prototype for a hackathon. All demo data is fictional. Discharge Saathi explains the hospital's own instructions; it is not a
medical device, does not diagnose and never changes a prescription.*
