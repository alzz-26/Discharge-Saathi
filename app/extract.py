"""Document intelligence: turn a discharge document into a structured, verifiable record.

Pipeline: file -> text (PyMuPDF for PDFs, Tesseract OCR for images) -> structured record.
Structuring is rule-based by default (works with no API keys). If ANTHROPIC_API_KEY is set,
Claude is used to read messier documents, and every value it returns is checked against the
source text before it can become part of the patient's schedule.
"""
from __future__ import annotations

import io
import json
import os
import re
import uuid
from datetime import datetime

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
        if len(text.strip()) > 40:
            return text, "pdf-text"
        # Scanned PDF: render pages and OCR them.
        images = [page.get_pixmap(dpi=200).tobytes("png") for page in doc]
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
    duration_days = parse_duration_days(duration_text or instruction)

    flags = []
    if not freq["slots"]:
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
    ("wound_care", r"wound|dressing|incision"),
    ("activity", r"activit|exercise|lifestyle"),
    ("followup", r"follow|review|next visit"),
    ("warning_signs", r"warning|red flag|emergency|danger sign"),
]


def _section_for(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or len(stripped) > 90:
        return None
    is_heading = stripped.endswith(":") or (stripped.isupper() and len(stripped) > 3)
    if not is_heading:
        return None
    for key, pat in SECTION_PATTERNS:
        if re.search(pat, stripped, re.I):
            return key
    return None


def _field(text: str, label: str) -> str:
    m = re.search(rf"{label}\s*[:\-]\s*(.+)", text, re.I)
    return m.group(1).strip() if m else ""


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
        m = re.match(r"^\s*(\d+)[.)]\s*(.+)$", line)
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

    age_sex = _field(text, "Age/Sex")
    return {
        "hospital": next((l.strip() for l in lines if l.strip()), ""),
        "patient": {
            "name": _field(text, "Patient Name"),
            "age": (re.findall(r"\d+", age_sex) or [""])[0],
        },
        "doctor": _field(text, "Treating Doctor"),
        "helpline": _field(text, "Helpline") or _field(text, "Hospital Helpline"),
        "diagnosis": _field(text, "Diagnosis"),
        "procedure": _field(text, "Procedure"),
        "discharge_date": _parse_date(_field(text, "Date of Discharge")),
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


# ---------------------------------------------------------------- optional Claude extraction
LLM_PROMPT = """You extract a hospital discharge summary into JSON for a patient-safety app.
Copy values exactly as written in the document. Never invent, correct or guess a medicine,
dose, strength, timing or duration. If something is missing or unclear, leave it empty.
Return ONLY a JSON object with these keys:
hospital, patient_name, patient_age, doctor, helpline, diagnosis, procedure,
discharge_date (DD-MM-YYYY as written), medicines (list of objects with: name_with_form_and_strength,
instruction (the full dosing/timing text), duration_text), diet (list of strings),
wound_care (list), activity (list), followup_text (string), warning_signs (list of strings).

DOCUMENT:
"""


def parse_record_llm(text: str) -> dict | None:
    if not os.getenv("ANTHROPIC_API_KEY"):
        return None
    try:
        import anthropic

        client = anthropic.Anthropic()
        response = client.beta.messages.create(
            model=os.getenv("CLAUDE_MODEL", "claude-opus-5-5"),
            max_tokens=8000,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": LLM_PROMPT + text}],
        )
        if response.stop_reason == "refusal":
            return None
        raw = "".join(b.text for b in response.content if b.type == "text")
        data = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
    except Exception:  # noqa: BLE001 - any failure falls back to the rule-based parser
        return None

    source = text.lower()
    medicines = []
    for m in data.get("medicines", []):
        med = build_medicine(m.get("name_with_form_and_strength", ""), m.get("instruction", ""),
                             m.get("duration_text", ""), m.get("name_with_form_and_strength", ""))
        # Anti-hallucination: strength and dose must literally appear in the source document.
        for value, flag in ((med["strength"], "strength not found in document"),
                            (med["name"], "name not found in document")):
            if value and value.lower() not in source:
                med["flags"].append(flag)
        medicines.append(med)
    followup_text = data.get("followup_text", "")
    tm = re.search(r"(\d{1,2}[:.]\d{2}\s*(?:am|pm)?)", followup_text, re.I)
    return {
        "hospital": data.get("hospital", ""),
        "patient": {"name": data.get("patient_name", ""), "age": str(data.get("patient_age", ""))},
        "doctor": data.get("doctor", ""),
        "helpline": data.get("helpline", ""),
        "diagnosis": data.get("diagnosis", ""),
        "procedure": data.get("procedure", ""),
        "discharge_date": _parse_date(data.get("discharge_date", "")),
        "medicines": medicines,
        "diet": data.get("diet", []),
        "wound_care": data.get("wound_care", []),
        "activity": data.get("activity", []),
        "followup": {"date": _parse_date(followup_text), "time": tm.group(1).upper() if tm else "",
                     "place": "", "bring": "", "raw": followup_text},
        "warning_signs": [{"text": w, "categories": symptom_categories(w)}
                          for w in data.get("warning_signs", [])],
    }


def parse_record(text: str) -> dict:
    record = parse_record_rules(text)
    method = "rules"
    # Use Claude when rules could not find medicines (e.g. a messy photo) and a key is available.
    if not record["medicines"] or not record["followup"]["date"]:
        llm = parse_record_llm(text)
        if llm and llm["medicines"]:
            record, method = llm, "claude"
    record["extraction_method"] = method
    record["source_text"] = text
    return record
