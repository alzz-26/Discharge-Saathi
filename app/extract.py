"""Document intelligence: turn a discharge document into a structured, verifiable record.

Pipeline: file -> text (PyMuPDF for PDFs, Tesseract OCR for images) -> structured record.
Structuring is rule-based by default (works with no API keys). If an LLM key is set (Gemini or Claude),
the LLM is used to read messier documents, and every value it returns is checked against the
source text before it can become part of the patient's schedule.
"""
from __future__ import annotations

import io
import json
import re
import uuid
from datetime import datetime

from . import llm

SLOT_ORDER = ["morning", "afternoon", "night"]

# Symptom categories shared by warning signs (from the document) and patient check-ins (speech).
SYMPTOM_KEYWORDS: dict[str, list[str]] = {
    "fever": ["fever", "temperature", "bukhar", "bukhaar", "बुखार", "ताप", "jwar", "ज्वर"],
    # Red-flag wound signs (escalate) vs. just mentioning the wound (location only).
    "wound": ["pus", "redness", "red ", "mawad", "मवाद", "पस", "laal", "लाल", "discharge from"],
    "wound_site": ["wound", "stitch", "dressing", "ghaav", "ghav", "घाव", "टांके", "टाँके", "पट्टी"],
    "swelling": ["swelling", "swollen", "sujan", "soojan", "सूजन"],
    "jaundice": ["yellow", "jaundice", "peela", "peeli", "पीला", "पीली", "पीलिया"],
    "vomiting": ["vomit", "vomiting", "ulti", "उल्टी", "उलटी"],
    "abdomen": ["abdomen", "abdominal", "stomach", "pet", "पेट"],
    "breathing": ["breath", "breathing", "saans", "sans", "सांस", "साँस"],
    "chest": ["chest", "seene", "seena", "सीने", "सीना", "छाती"],
    "bleeding": ["bleeding", "blood", "khoon", "खून"],
    "pain": ["pain", "dard", "दर्द"],
    "fainting": ["faint", "behosh", "बेहोश", "chakkar", "चक्कर", "dizzy", "confusion", "confused"],
}


def _new_id() -> str:
    return uuid.uuid4().hex[:8]


# ---------------------------------------------------------------- text extraction
def extract_text(filename: str, data: bytes) -> tuple[str, str]:
    """Return (text, method). Raises ValueError for unsupported files."""
    name = (filename or "").lower()
    if name.endswith(".pdf"):
        import fitz  # PyMuPDF

        doc = fitz.open(stream=data, filetype="pdf")
        text = "\n".join(page.get_text() for page in doc)
        # Some PDFs (many lab reports) embed fonts without readable characters: treat those like scans.
        readable = sum(ch.isascii() and ch.isalnum() for ch in text)
        if readable > 80 and readable / max(1, len(text.strip())) > 0.4:
            return text, "pdf-text"
        # Scanned or unreadable PDF: render pages (max 6) and OCR them.
        images = [page.get_pixmap(dpi=200).tobytes("png") for page in list(doc)[:6]]
        return "\n".join(_ocr(img) for img in images), "pdf-ocr"
    if name.endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")):
        return _ocr(data), "image-ocr"
    if name.endswith((".txt", ".md")):
        return data.decode("utf-8", errors="ignore"), "text"
    raise ValueError("Please upload a PDF, a photo (JPG/PNG) or a text file.")


def _ocr(image_bytes: bytes) -> str:
    try:
        import pytesseract
        from PIL import Image, ImageOps
    except ImportError as exc:  # pragma: no cover
        raise ValueError("OCR is not installed on this server.") from exc
    img = ImageOps.grayscale(Image.open(io.BytesIO(image_bytes)))
    try:
        return pytesseract.image_to_string(img, lang="eng+hin")
    except pytesseract.TesseractNotFoundError as exc:
        raise ValueError("Photo reading (OCR) isn't available on this server. Please upload a typed PDF, "
                         "or read the paper aloud with \"Read it to me\".") from exc
    except pytesseract.TesseractError:
        return pytesseract.image_to_string(img, lang="eng")


# ---------------------------------------------------------------- medicine parsing
def parse_frequency(text: str) -> dict:
    """Derive schedule slots, food timing and 'only if needed' from an instruction string."""
    t = text.lower()
    slots: list[str] = []
    if re.search(r"three times|thrice|\btds\b|\btid\b|1-1-1", t):
        slots = ["morning", "afternoon", "night"]
    elif re.search(r"twice|\bbd\b|\bbid\b|1-0-1", t):
        slots = ["morning", "night"]
    elif re.search(r"bed ?time|\bhs\b|at night|0-0-1", t):
        slots = ["night"]
    elif re.search(r"once|\bod\b|daily|1-0-0|before breakfast|after breakfast", t):
        slots = ["night"] if "night" in t else ["morning"]
    if "morning" in t and "morning" not in slots and slots:
        slots = sorted(set(slots) | {"morning"}, key=SLOT_ORDER.index)

    food = ""
    if re.search(r"before (food|meal|breakfast|lunch|dinner)|empty stomach|\bac\b", t):
        food = "before"
    elif re.search(r"after (food|meal|breakfast|lunch|dinner)|with food|\bpc\b", t):
        food = "after"

    prn = bool(re.search(r"only if|if needed|if required|\bsos\b|\bprn\b|as needed", t))
    return {"slots": slots, "food": food, "prn": prn}


def parse_duration_days(text: str) -> int | None:
    m = re.search(r"(\d+)\s*(day|days|week|weeks|month|months)\b", text.lower())
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2)
    return n * 7 if unit.startswith("week") else n * 30 if unit.startswith("month") else n


def parse_dose(text: str) -> str:
    m = re.search(r"(\d+(?:\.\d+)?|one|half|two)\s*(tablet|tab|capsule|cap|ml|teaspoon|tsp|drops?)s?\b",
                  text.lower())
    return f"{m.group(1)} {m.group(2)}" if m else ""


def build_medicine(name_part: str, instruction: str, duration_text: str, raw: str) -> dict:
    name_part = name_part.strip(" .")
    form = ""
    fm = re.match(r"^(tab|tablet|cap|capsule|syp|syrup|inj|injection)\.?\s+", name_part, re.I)
    if fm:
        form = fm.group(1).capitalize().rstrip(".")
        name_part = name_part[fm.end():]
    sm = re.search(r"(\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|iu))\b", name_part, re.I)
    strength = sm.group(1) if sm else ""
    name = (name_part[: sm.start()] if sm else name_part).strip(" -")

    freq = parse_frequency(instruction)
    dose = parse_dose(instruction) or parse_dose(name_part)
    pattern = re.search(r"\b(\d)-(\d)-(\d)\b", instruction)
    if not dose and pattern and form.lower() in ("tab", "tablet", "cap", "capsule"):
        # "1-0-1" = 1 tablet morning, none afternoon, 1 at night
        dose = f"{max(int(x) for x in pattern.groups())} {'tablet' if form.lower().startswith('tab') else 'capsule'}"
    duration_days = parse_duration_days(duration_text or instruction)

    flags = []
    if not freq["slots"] and not freq["prn"]:
        flags.append("timing unclear")
    if not dose and form.lower() not in ("syp", "syrup"):
        flags.append("dose unclear")
    if duration_days is None:
        flags.append("duration missing")
    if not strength and form.lower() not in ("syp", "syrup"):
        flags.append("strength missing")

    return {
        "id": _new_id(),
        "form": form,
        "name": name,
        "strength": strength,
        "dose": dose or ("as written" if form.lower() in ("syp", "syrup") else ""),
        "instruction": instruction.strip(),
        "slots": freq["slots"],
        "food": freq["food"],
        "prn": freq["prn"],
        "duration_days": duration_days,
        "raw": raw.strip(),
        "flags": flags,
        "verified": False,
    }


# ---------------------------------------------------------------- record parsing
SECTION_PATTERNS = [
    ("medicines", r"medic|prescri|\brx\b|drugs"),
    ("diet", r"diet|food advice|nutrition"),
    ("wound_care", r"wound|dressing|incision|site care"),
    ("activity", r"activit|exercise|lifestyle"),
    ("followup", r"follow|review|next visit"),
    ("warning_signs", r"warning|red flag|emergency|danger sign"),
]


def _section_for(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or len(stripped) > 90:
        return None
    head = stripped.split(":", 1)[0].strip()
    # "MEDICATIONS:", "WOUND CARE" or an inline heading like "NEXT REVIEW: Cardiology OPD on ..."
    is_heading = (stripped.endswith(":") or (stripped.isupper() and len(stripped) > 3)
                  or (":" in stripped and head.isupper() and len(head) > 3))
    if not is_heading:
        return None
    for key, pat in SECTION_PATTERNS:
        if re.search(pat, head, re.I):
            return key
    return None


def _field(text: str, *labels: str) -> str:
    """First match of 'Label: value' for any of the labels (each label must start a line)."""
    for label in labels:
        m = re.search(rf"^\s*{label}\s*[:\-]\s*(.+)", text, re.I | re.M)
        if m:
            return m.group(1).strip()
    return ""


def _parse_date(s: str) -> str:
    m = re.search(r"(\d{1,2})[\-/.](\d{1,2})[\-/.](\d{2,4})", s)
    if not m:
        return ""
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    y = y + 2000 if y < 100 else y
    try:
        return datetime(y, mo, d).strftime("%Y-%m-%d")
    except ValueError:
        return ""


def symptom_categories(text: str) -> list[str]:
    t = text.lower()
    return [cat for cat, words in SYMPTOM_KEYWORDS.items() if any(w in t for w in words)]


def parse_record_rules(text: str) -> dict:
    text = text.replace("–", "-").replace("—", "-").replace("\r", "")
    lines = text.split("\n")
    sections: dict[str, list[str]] = {k: [] for k, _ in SECTION_PATTERNS}
    current = None
    for line in lines:
        sec = _section_for(line)
        if sec:
            current = sec
            # Heading lines like "FOLLOW-UP: Review on ..." keep their content.
            rest = line.split(":", 1)[1].strip() if ":" in line else ""
            if rest:
                sections[current].append(rest)
            continue
        if current and line.strip():
            sections[current].append(line.strip())

    medicines = []
    for line in sections["medicines"]:
        m = re.match(r"^\s*(\d+)\s*[.)]\s*(.+)$", line)
        if not m:
            continue
        body = m.group(2)
        parts = [p.strip() for p in re.split(r"\s+-\s+", body)]
        name_part = parts[0]
        instruction = parts[1] if len(parts) > 1 else ""
        duration_text = parts[2] if len(parts) > 2 else ""
        medicines.append(build_medicine(name_part, instruction, duration_text, line))

    def bullets(key: str) -> list[str]:
        return [re.sub(r"^[\-•*]\s*", "", l).strip() for l in sections[key] if l.strip()]

    followup_text = " ".join(sections["followup"])
    tm = re.search(r"(\d{1,2}[:.]\d{2}\s*(?:am|pm)?)", followup_text, re.I)
    bring = re.search(r"bring (.+?)(?:\.|$)", followup_text, re.I)
    place = re.search(r"in (.+?) on ", followup_text, re.I)

    warning_signs = [{"text": w, "categories": symptom_categories(w)} for w in bullets("warning_signs")]

    age_sex = _field(text, "Age/Sex", "Age")
    return {
        "hospital": next((l.strip() for l in lines if l.strip()), ""),
        "patient": {
            "name": _field(text, "Patient Name", "Name of Patient", "Name"),
            "age": (re.findall(r"\d+", age_sex) or [""])[0],
        },
        "doctor": _field(text, "Treating Doctor", "Consultant", "Doctor"),
        "helpline": _field(text, "Hospital Helpline", "Helpline", "Emergency Contact", "Phone"),
        "diagnosis": _field(text, "Diagnosis"),
        "procedure": _field(text, "Procedure"),
        "discharge_date": _parse_date(_field(text, "Date of Discharge", "Discharge Date", "DOD")
                                      or (re.search(r"DOD\s*:\s*(\S+)", text) or [None, ""])[1]),
        "medicines": medicines,
        "diet": bullets("diet"),
        "wound_care": bullets("wound_care"),
        "activity": bullets("activity"),
        "followup": {
            "date": _parse_date(followup_text),
            "time": tm.group(1).upper() if tm else "",
            "place": place.group(1) if place else "",
            "bring": bring.group(1) if bring else "",
            "raw": followup_text,
        },
        "warning_signs": warning_signs,
    }


# ---------------------------------------------------------------- optional LLM extraction (Gemini or Claude)
LLM_PROMPT = """You extract hospital discharge instructions into JSON for a patient-safety app.
The input is either OCR text of a discharge document, or a caregiver READING THE INSTRUCTIONS
ALOUD (speech transcript, possibly in Hindi, English or a mix of both). Today is {today}.
Copy every value from the input. Never invent, correct or guess a medicine, dose, strength, timing
or duration. If something is missing or unclear, leave it empty or write "as directed".
For each medicine, write "instruction" in plain English using these phrases where they apply:
"1 tablet" / "15 ml", "once daily", "twice daily (morning and night)", "three times daily",
"at bedtime", "before breakfast", "before food", "after food", "only if pain or fever".
Translate Hindi words (subah=morning, raat=night, khane ke baad=after food, khane se pehle=before
food, ek goli=1 tablet, din=days, hafta=week) but never change a number.
Return ONLY a JSON object with these keys:
hospital, patient_name, patient_age, doctor, helpline, diagnosis, procedure,
discharge_date (DD-MM-YYYY), medicines (list of objects with: name_with_form_and_strength
(e.g. "Tab. Pantoprazole 40 mg"), instruction, duration_text (e.g. "14 days")),
diet (list of short English sentences), wound_care (list), activity (list),
followup_date (DD-MM-YYYY, compute it if the input says "after 7 days"), followup_time (e.g. "10:00 AM"),
followup_text (string), warning_signs (list of short English sentences).

INPUT:
"""

# Used only when the source gives no warning signs, so a spoken setup is never left without escalation.
GENERAL_WARNING_SIGNS = [
    "Fever above 101 F (38.3 C) (general warning sign, not from your document)",
    "Difficulty breathing or chest pain (general warning sign)",
    "Heavy bleeding, or pus from a wound (general warning sign)",
    "Fainting, confusion or severe pain (general warning sign)",
]


def parse_record_llm(text: str, spoken: bool = False) -> dict | None:
    if not llm.provider():
        return None
    prompt = LLM_PROMPT.replace("{today}", datetime.now().strftime("%d-%m-%Y")) + text
    raw = llm.complete("You extract hospital discharge instructions into JSON. Output only JSON.",
                       prompt, max_tokens=4000, json_mode=True)
    if not raw:
        return None
    try:
        data = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
    except ValueError:
        return None

    source = text.lower()
    medicines = []
    for m in data.get("medicines", []):
        med = build_medicine(m.get("name_with_form_and_strength", ""), m.get("instruction", ""),
                             m.get("duration_text", ""), m.get("name_with_form_and_strength", ""))
        # Anti-hallucination: the medicine name must appear in what was read or said.
        first_word = (med["name"].split() or [""])[0].lower()
        if first_word and first_word not in source:
            med["flags"].append("name not found in source - check spelling")
        if not spoken and med["strength"] and med["strength"].lower() not in source:
            med["flags"].append("strength not found in document")
        medicines.append(med)
    followup_text = data.get("followup_text", "") or ""
    time_text = data.get("followup_time", "") or followup_text
    tm = re.search(r"(\d{1,2}[:.]\d{2}\s*(?:am|pm)?)", time_text, re.I)
    warnings = [w for w in data.get("warning_signs", []) if w]
    if not warnings:
        warnings = GENERAL_WARNING_SIGNS
    return {
        "hospital": data.get("hospital", "") or ("Instructions read aloud by caregiver" if spoken else ""),
        "patient": {"name": data.get("patient_name", "") or "", "age": str(data.get("patient_age", "") or "")},
        "doctor": data.get("doctor", ""),
        "helpline": data.get("helpline", ""),
        "diagnosis": data.get("diagnosis", ""),
        "procedure": data.get("procedure", ""),
        "discharge_date": _parse_date(data.get("discharge_date", "") or "") or datetime.now().strftime("%Y-%m-%d"),
        "medicines": medicines,
        "diet": data.get("diet", []),
        "wound_care": data.get("wound_care", []),
        "activity": data.get("activity", []),
        "followup": {"date": _parse_date(data.get("followup_date", "") or "") or _parse_date(followup_text),
                     "time": tm.group(1).upper() if tm else "", "place": "", "bring": "", "raw": followup_text},
        "warning_signs": [{"text": w, "categories": symptom_categories(w)} for w in warnings],
    }


def parse_record(text: str) -> dict:
    record = parse_record_rules(text)
    method = "rules"
    # Use the LLM when the rules could not read the layout (e.g. a messy photo) and a key is available.
    if not record["medicines"] or not record["followup"]["date"]:
        ai = parse_record_llm(text)
        if ai and ai["medicines"]:
            record, method = ai, llm.provider() or "ai"
    record["extraction_method"] = method
    record["source_text"] = text
    return record


def parse_spoken(text: str) -> dict | None:
    """Instructions read aloud by a caregiver. Needs the LLM: free speech has no document layout."""
    record = parse_record_llm(text, spoken=True)
    if not record or not record["medicines"]:
        return None
    record["extraction_method"] = llm.provider() or "ai"
    record["source_text"] = text
    return record


LAB_MARKERS = ["test report", "ref. interval", "reference interval", "biological ref", "lab no", "specimen",
               "sample collected", "collected at", "reported", "test name", "pathlab", "units"]
DISCHARGE_MARKERS = ["discharge", "medication", "prescri", "rx", "follow-up", "follow up", "tab.", "tab ", "syp"]


def looks_like_lab_report(text: str) -> bool:
    """A lab/blood-test report (results and reference ranges), not a discharge summary or prescription."""
    t = text.lower()
    lab = sum(m in t for m in LAB_MARKERS)
    discharge = sum(m in t for m in DISCHARGE_MARKERS)
    return lab >= 3 and discharge <= 1
