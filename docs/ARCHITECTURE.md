# Architecture

```
Patient / caregiver  ── voice, document upload, spoken questions
        │
Voice layer          ── Wispr Flow API (STT, hi+en, dictionary context) · browser STT fallback · browser TTS
        │
Document intelligence ── PyMuPDF text · Tesseract OCR (eng+hin) · rule parser · optional Claude extraction
        │                 · source-text verification · ambiguity flags
        │
Orchestration        ── Medicine agent (verified schedule, taken status)
                        Instruction agent (diet / wound / activity, plain-language Hindi)
                        Follow-up agent (date, time, place, what to bring, teach-back)
                        Safety agent (deterministic warning-sign matching, escalation)
        │
Patient record       ── verified medicines, instructions, follow-up, check-ins, alerts
        │
Spoken, personalised reply in the patient's language
```

## Data model (production)

| Table | Key fields |
| --- | --- |
| patients | patient_id, name, age, preferred_language |
| discharge_records | record_id, patient_id, hospital, discharge_date, source_document, extraction_method |
| medicines | medicine_id, record_id, name, strength, dose, slots, food, prn, duration_days, flags, verified_by, verified_at |
| care_instructions | instruction_id, record_id, category, text, simplified_text |
| appointments | appointment_id, patient_id, date, time, place |
| recovery_logs | log_id, patient_id, said, level, matched_warning, created_at |
| conversations | conversation_id, patient_id, transcript, language |
| caregivers | caregiver_id, patient_id, consent_status |

The prototype keeps this in memory per session. Every extracted value keeps its source line, its
verification status and any corrections. Records must be access-controlled and encrypted, following
India's DPDP Act consent rules.

## Third-party dependencies and fallbacks

| Dependency | Used for | If it gets costly or stops |
| --- | --- | --- |
| Wispr Flow API | Speech-to-text | Browser speech recognition (already built in); other Indic STT (Bhashini, Sarvam) behind the same `/api/transcribe` |
| Claude API | Messy-document extraction, free-form answers | Rules engine already handles the core flow; the safety path never depends on it |
| Tesseract OCR | Photographed documents | Open source, runs in our container; no per-call cost |
| Browser speech synthesis | Spoken replies | Cloud TTS for more Indian languages |
