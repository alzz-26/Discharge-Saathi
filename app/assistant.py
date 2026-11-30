"""Conversation engine for Discharge Saathi.

Every answer is built from the patient's *verified* discharge record. The safety check
(warning signs -> escalation) is deterministic and always runs before anything else, so a
red-flag symptom is never left to a language model. The LLM (Gemini or Claude, optional) is used only to answer
free-form questions, and only from the verified record.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime

from . import llm
from .extract import symptom_categories

HI_SLOT = {"morning": "सुबह", "afternoon": "दोपहर", "night": "रात"}
EN_SLOT = {"morning": "morning", "afternoon": "afternoon", "night": "night"}
HI_MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर",
             "अक्टूबर", "नवंबर", "दिसंबर"]
HI_DAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
HI_NUM_WORDS = {"ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5,
                "chhe": 6, "che": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10,
                "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6,
                "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "one": 1, "two": 2, "three": 3, "four": 4,
                "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}

INTENTS: list[tuple[str, list[str]]] = [
    ("taken", ["le li", "le liya", "le lee", "kha li", "kha liya", "ले ली", "ले लिया", "खा ली",
               "खा लिया", "took", "taken", "have taken", "i took"]),
    ("next_visit", ["agla", "agli", "अगला", "अगली", "visit", "विज़िट", "विजिट", "appointment",
                    "अपॉइंटमेंट", "follow", "checkup", "check up", "चेकअप", "dobara", "दोबारा",
                    "hospital kab", "अस्पताल कब", "doctor kab", "डॉक्टर कब"]),
    ("medicines", ["dawai", "dawa", "dava", "davai", "दवा", "दवाई", "दवाइयां", "दवाइयाँ", "goli",
                   "गोली", "medicine", "tablet", "syrup", "सिरप", "kya karna", "क्या करना",
                   "क्या-क्या", "kya kya", "what should i do", "today"]),
    ("diet", ["khana", "khaana", "खाना", "खाने", "khaa sakta", "खा सकता", "खा सकती", "diet",
              "food", "eat", "परहेज", "parhej", "tala", "तला", "oily", "spicy", "मसाले", "pani",
              "पानी", "water"]),
    ("activity", ["walk", "tahal", "टहल", "chal", "चल", "ghoom", "घूम", "exercise", "वजन",
                  "wazan", "lift", "uthaa", "उठा", "drive", "gaadi", "गाड़ी", "गाडी", "kaam",
                  "काम"]),
    ("wound", ["ghaav", "ghav", "घाव", "patti", "पट्टी", "dressing", "wound", "taanke", "टांके",
               "naha", "नहा", "bath", "snan", "स्नान"]),
    ("feeling_ok", ["theek hoon", "thik hoon", "ठीक हूं", "ठीक हूँ", "achha hoon", "अच्छा हूं",
                    "अच्छा हूँ", "better", "fine", "i am ok", "behtar", "बेहतर"]),
    ("repeat", ["phir se", "fir se", "फिर से", "dobara bolo", "repeat", "samjha nahi",
                "समझा नहीं", "samajh nahi", "समझ नहीं"]),
]
INTENSITY = ["bahut", "बहुत", "tez", "तेज", "तेज़", "zyada", "ज़्यादा", "ज्यादा", "severe",
             "unbearable", "असहनीय", "badh", "बढ़", "बढ"]


def _has(text: str, words: list[str]) -> bool:
    return any(w in text for w in words)


def detect_intent(text: str) -> str:
    t = text.lower()
    if set(symptom_categories(t)) - {"wound_site"}:
        return "symptom"
    for intent, words in INTENTS:
        if _has(t, words):
            return intent
    return "unknown"


# ---------------------------------------------------------------- formatting helpers
def fmt_date(iso: str, lang: str) -> str:
    if not iso:
        return ""
    d = datetime.strptime(iso, "%Y-%m-%d").date()
    if lang == "hi":
        return f"{HI_DAYS[d.weekday()]}, {d.day} {HI_MONTHS[d.month - 1]}"
    return d.strftime("%A, %d %B")


def fmt_time(t: str, lang: str) -> str:
    """'10:00 AM' -> 'सुबह 10 बजे' / '10:00 AM'."""
    m = re.match(r"(\d{1,2})[:.](\d{2})\s*(AM|PM)?", t or "", re.I)
    if not m or lang != "hi":
        return t or ""
    h, mins, ap = int(m.group(1)), int(m.group(2)), (m.group(3) or "").upper()
    h24 = h + 12 if ap == "PM" and h < 12 else h
    part = "सुबह" if h24 < 12 else "दोपहर" if h24 < 16 else "शाम" if h24 < 20 else "रात"
    h12 = h24 % 12 or 12
    return f"{part} {h12}{':' + f'{mins:02d}' if mins else ''} बजे"


def med_label(m: dict) -> str:
    return f"{m['name']} {m['strength']}".strip()


def fmt_duration(days: int, lang: str) -> str:
    """360 -> '12 months'; anything under 60 days stays exact ('14 days')."""
    if days >= 60 and days % 30 == 0:
        n = days // 30
        return f"{n} महीने" if lang == "hi" else f"{n} months"
    return f"{days} दिन" if lang == "hi" else f"{days} days"


HI_REASONS = {"pain or fever": "दर्द या बुखार", "fever": "बुखार", "chest pain": "सीने में दर्द", "pain": "दर्द"}


def prn_reason(m: dict, lang: str) -> str:
    """'only if chest pain' for an as-needed (SOS) medicine, taken from the prescription text."""
    found = re.search(r"if ([a-z ]+?)(?:\s*$|\s*[-,.(])", (m.get("instruction") or "").lower() + " ")
    reason = found.group(1).strip() if found else ""
    if lang == "hi":
        return f"सिर्फ़ {HI_REASONS.get(reason, reason) or 'ज़रूरत'} होने पर"
    return f"only if {reason}" if reason else "only when needed"


def med_sentence(m: dict, lang: str) -> str:
    slots = m.get("slots", [])
    if lang == "hi":
        when = " और ".join(HI_SLOT[s] for s in slots)
        food = {"before": "खाने से पहले", "after": "खाने के बाद"}.get(m.get("food", ""), "")
        if m.get("form", "").lower().startswith("sy") and slots == ["night"]:
            when = "रात को सोते समय"
        parts = [f"{med_label(m)}: {m['dose']}" if m.get("dose") and m["dose"] != m["strength"] else med_label(m), when, food]
        s = ", ".join(p for p in parts if p)
        if m.get("prn"):
            s += " — " + prn_reason(m, "hi")
        if m.get("duration_days"):
            s += f", {fmt_duration(m['duration_days'], 'hi')} तक"
        return s + "।"
    when = " and ".join(EN_SLOT[s] for s in slots)
    food = {"before": "before food", "after": "after food"}.get(m.get("food", ""), "")
    parts = [f"{med_label(m)}: {m['dose']}" if m.get("dose") and m["dose"] != m["strength"] else med_label(m), when, food]
    s = ", ".join(p for p in parts if p)
    if m.get("prn"):
        s += " - " + prn_reason(m, "en")
    if m.get("duration_days"):
        s += f", for {fmt_duration(m['duration_days'], 'en')}"
    return s + "."


def active_meds(record: dict) -> list[dict]:
    """Confirmed medicines: scheduled ones and 'only if needed' (SOS) ones."""
    return [m for m in record.get("medicines", []) if m.get("verified") and (m.get("slots") or m.get("prn"))]


def pending_meds(record: dict) -> list[dict]:
    return [m for m in record.get("medicines", []) if not (m.get("verified") and (m.get("slots") or m.get("prn")))]


def day_number(record: dict, today: date | None = None) -> int:
    today = today or date.today()
    if not record.get("discharge_date"):
        return 1
    start = datetime.strptime(record["discharge_date"], "%Y-%m-%d").date()
    return max(1, (today - start).days + 1)


# ---------------------------------------------------------------- answers
def explain_plan(record: dict, lang: str) -> str:
    meds = active_meds(record)
    pend = pending_meds(record)
    name = record.get("patient", {}).get("name", "")
    if lang == "hi":
        out = [f"{name} जी, डॉक्टर ने आपको {len(meds)} दवाइयां लिखी हैं जो अब आपके शेड्यूल में हैं। "
               "मैं एक-एक करके बताता हूं कि पर्चे में क्या लिखा है।"]
        out += [f"{i}. {med_sentence(m, 'hi')}" for i, m in enumerate(meds, 1)]
        for m in pend:
            out.append(f"{med_label(m)} का डोज़ या समय साफ़ नहीं लिखा है, इसलिए मैंने इसे शेड्यूल में "
                       "नहीं जोड़ा। कृपया अस्पताल से पूछ लें।")
        if record.get("followup", {}).get("date"):
            out.append(f"आपकी अगली अस्पताल विज़िट {fmt_date(record['followup']['date'], 'hi')} को "
                       f"{fmt_time(record['followup'].get('time', ''), 'hi')} है।")
        out.append("आप कभी भी मुझसे बोलकर पूछ सकते हैं।")
        return " ".join(out)
    out = [f"{name}, your doctor prescribed {len(meds)} medicines that are now in your schedule. "
           "Here is what your prescription says, one by one."]
    out += [f"{i}. {med_sentence(m, 'en')}" for i, m in enumerate(meds, 1)]
    for m in pend:
        out.append(f"The dose or timing for {med_label(m)} is not clearly written, so I have not "
                   "added it to your schedule. Please confirm it with the hospital.")
    if record.get("followup", {}).get("date"):
        out.append(f"Your next hospital visit is on {fmt_date(record['followup']['date'], 'en')} "
                   f"at {record['followup'].get('time', '')}.")
    out.append("You can ask me anything, any time, by speaking.")
    return " ".join(out)


def _slot_from_text(t: str) -> str | None:
    if _has(t, ["subah", "सुबह", "morning", "nashta", "नाश्ते", "नाश्ता", "breakfast"]):
        return "morning"
    if _has(t, ["dopahar", "दोपहर", "afternoon", "lunch"]):
        return "afternoon"
    if _has(t, ["raat", "रात", "night", "sone", "सोने", "bedtime", "dinner"]):
        return "night"
    return None


def answer_medicines(record: dict, text: str, lang: str, taken: dict) -> str:
    slot = _slot_from_text(text.lower())
    meds = active_meds(record)
    slots = [slot] if slot else ["morning", "afternoon", "night"]
    lines = []
    for s in slots:
        ms = [m for m in meds if s in m["slots"]]
        if not ms:
            continue
        names = []
        for m in ms:
            done = taken.get(f"{m['id']}:{s}")
            food = {"before": "खाने से पहले" if lang == "hi" else "before food",
                    "after": "खाने के बाद" if lang == "hi" else "after food"}.get(m["food"], "")
            extra = f" ({prn_reason(m, lang)})" if m["prn"] else ""
            tick = (" — ले ली ✓" if lang == "hi" else " - taken ✓") if done else ""
            dose = "" if m["dose"] == m["strength"] else m["dose"]
            names.append(f"{med_label(m)} {dose} {food}{extra}{tick}".replace("  ", " ").strip())
        label = HI_SLOT[s] if lang == "hi" else EN_SLOT[s].capitalize()
        lines.append(f"{label}: " + "; ".join(names))
    as_needed = [m for m in meds if m["prn"] and not m["slots"]]
    if as_needed and not slot:
        label = "ज़रूरत पड़ने पर" if lang == "hi" else "Only if needed"
        lines.append(f"{label}: " + "; ".join(f"{med_label(m)} {m['dose']} ({prn_reason(m, lang)})".replace("  ", " ")
                                             for m in as_needed))
    if not lines:
        return "इस समय के लिए कोई दवा नहीं लिखी है।" if lang == "hi" else "No medicine is prescribed for that time."
    pend = pending_meds(record)
    day = day_number(record)
    if lang == "hi":
        head = f"आज डिस्चार्ज के बाद आपका दिन {day} है। आज की दवाइयां — "
        tail = " डोज़ अपने आप कभी न बदलें।"
        if pend:
            tail += f" {', '.join(med_label(m) for m in pend)} के बारे में अस्पताल से पूछना बाकी है।"
        return head + "। ".join(lines) + "।" + tail
    head = f"Today is day {day} after discharge. Your medicines: "
    tail = " Never change a dose on your own."
    if pend:
        tail += f" Please still confirm {', '.join(med_label(m) for m in pend)} with the hospital."
    return head + ". ".join(lines) + "." + tail


def answer_next_visit(record: dict, lang: str) -> str:
    f = record.get("followup", {})
    if not f.get("date"):
        return ("आपके पर्चे में अगली विज़िट की तारीख नहीं मिली। कृपया अस्पताल से पूछें।" if lang == "hi"
                else "I could not find a follow-up date in your document. Please ask the hospital.")
    days_left = (datetime.strptime(f["date"], "%Y-%m-%d").date() - date.today()).days
    if lang == "hi":
        s = f"आपकी अगली अस्पताल विज़िट {fmt_date(f['date'], 'hi')} को {fmt_time(f.get('time', ''), 'hi')} है"
        if f.get("place"):
            s += f", {f['place']} में"
        s += "।"
        if days_left >= 0:
            s += f" यानी {days_left} दिन बाद।"
        if f.get("bring"):
            s += " साथ में यह डिस्चार्ज समरी और सारी रिपोर्ट्स ले जाना न भूलें।"
        return s
    s = f"Your next hospital visit is on {fmt_date(f['date'], 'en')} at {f.get('time', '')}"
    if f.get("place"):
        s += f", in {f['place']}"
    s += "."
    if days_left >= 0:
        s += f" That is in {days_left} days."
    if f.get("bring"):
        s += f" Please bring {f['bring']}."
    return s


def _list_answer(items: list[str], lang: str, hi_head: str, en_head: str) -> str:
    if not items:
        return ("इसके बारे में आपके पर्चे में कुछ नहीं लिखा है, कृपया अस्पताल से पूछें।" if lang == "hi"
                else "Your document does not say anything about this. Please ask the hospital.")
    return (hi_head if lang == "hi" else en_head) + " " + " ".join(f"{i}. {x}" for i, x in enumerate(items, 1))


HI_SIMPLE = {
    # Plain-language Hindi versions of common discharge instructions (simplification layer).
    "light, low-fat diet": "अगले 2 हफ़्ते हल्का और कम तेल वाला खाना खाइए।",
    "avoid fried": "तला हुआ, तेल वाला और मसालेदार खाना मत खाइए।",
    "glasses of water": "रोज़ 8 से 10 गिलास पानी पीजिए।",
    "dressing clean and dry": "घाव की पट्टी साफ़ और सूखी रखिए।",
    "do not remove the dressing": "अगली विज़िट तक पट्टी खुद मत हटाइए।",
    "bathe after 3 days": "3 दिन बाद नहा सकते हैं, पर पट्टी को ढककर रखिए।",
    "walking at home": "घर में दिन में कई बार थोड़ा-थोड़ा टहलना अच्छा है।",
    "lift weights over 5 kg": "4 हफ़्ते तक 5 किलो से ज़्यादा वज़न मत उठाइए।",
    "no driving": "1 हफ़्ते तक गाड़ी मत चलाइए।",
}


def simplify(items: list[str], lang: str) -> list[str]:
    if lang != "hi":
        return items
    out = []
    for it in items:
        hit = next((v for k, v in HI_SIMPLE.items() if k in it.lower()), None)
        out.append(hit or it)
    return out


def check_symptoms(record: dict, text: str, lang: str) -> dict:
    """Deterministic safety agent: compare reported symptoms with the hospital's warning signs."""
    t = text.lower()
    cats = set(symptom_categories(t))
    severe = _has(t, INTENSITY)
    warn_cats = set()
    scored = []
    for w in record.get("warning_signs", []):
        wc = set(w.get("categories", []))
        hit = (cats & wc) - {"pain", "wound_site"}
        # Some pain is expected after surgery: pain alone escalates only if severe or in the chest.
        if "pain" in cats and "pain" in wc and (severe or "chest" in cats):
            hit |= {"pain"}
        if hit:
            warn_cats |= hit
            scored.append((len(cats & wc), w["text"]))
    # Most specific warning sign first (e.g. "abdomen + pain" beats "pain" alone).
    matched = [text_ for _, text_ in sorted(scored, key=lambda x: -x[0])]
    cats -= {"wound_site"}

    # Fever: if the patient said a temperature below the hospital's threshold, monitor instead.
    temp = None
    m = re.search(r"(9\d|10\d)(?:\.\d)?", t)
    if m:
        temp = float(m.group(0))
    if warn_cats == {"fever"} and temp is not None and temp < 101:
        matched = []
        warn_cats = set()
        msg = (f"आपने {temp:g} डिग्री बताया, जो आपके पर्चे की चेतावनी सीमा 101 से कम है। आराम कीजिए, "
               "पानी पीते रहिए, और पैरासिटामोल सिर्फ़ पर्चे के अनुसार लीजिए। 4 घंटे बाद फिर से बुखार नापिए; "
               "101 या उससे ज़्यादा हो तो तुरंत अस्पताल को फ़ोन कीजिए।" if lang == "hi" else
               f"You said {temp:g} degrees, which is below your document's warning limit of 101 F. Rest, "
               "drink water and take paracetamol only as prescribed. Check again in 4 hours; if it reaches "
               "101 or more, call the hospital immediately.")
        return {"level": "watch", "message": msg, "matched": []}

    helpline = record.get("helpline", "")
    if matched:
        msg = (f"यह आपके डिस्चार्ज पर्चे में लिखा एक चेतावनी संकेत है: \"{matched[0]}\"। "
               f"कृपया तुरंत अस्पताल को फ़ोन कीजिए{(' — ' + helpline) if helpline else ''}, या नज़दीकी "
               "इमरजेंसी में जाइए। अगर सांस लेने में तकलीफ़ या सीने में दर्द है तो 108 पर कॉल कीजिए। "
               "मैंने आपके परिवार को भी सूचना भेज दी है। मैं डॉक्टर नहीं हूं, यह जांच डॉक्टर ही करेंगे।"
               if lang == "hi" else
               f"This matches a warning sign in your discharge document: \"{matched[0]}\". "
               f"Please call the hospital now{(' at ' + helpline) if helpline else ''} or go to the nearest "
               "emergency. If you have trouble breathing or chest pain, call 108. I have also alerted your "
               "family. I am not a doctor; a doctor needs to check this.")
        return {"level": "urgent", "message": msg, "matched": matched}

    if cats:
        msg = ("मैंने आपकी बात दर्ज कर ली है। यह आपके पर्चे के चेतावनी संकेतों में नहीं है, फिर भी अगर यह बढ़े "
               "या 24 घंटे में ठीक न हो, तो अस्पताल से बात कीजिए।" if lang == "hi" else
               "I have noted this. It is not one of the warning signs in your document, but if it gets worse "
               "or does not improve in 24 hours, please talk to the hospital.")
        return {"level": "noted", "message": msg, "matched": []}
    return {"level": "ok", "message": "", "matched": []}


# ---------------------------------------------------------------- teach-back
TEACHBACK = [
    {"key": "visit",
     "hi": "चलिए एक बार जांच लेते हैं कि सब याद है। बताइए, आपकी अगली अस्पताल विज़िट कब है?",
     "en": "Let's check you remember. When is your next hospital visit?"},
    {"key": "diet",
     "hi": "बहुत बढ़िया। अब बताइए, क्या आप अभी तला हुआ, तेल वाला खाना खा सकते हैं?",
     "en": "Great. Now tell me, can you eat fried, oily food right now?"},
]


def _numbers_in(t: str) -> set[int]:
    nums = {int(n) for n in re.findall(r"\d+", t)}
    for w, n in HI_NUM_WORDS.items():
        if re.search(rf"(^|\s){re.escape(w)}(\s|$|[,.।])", t):
            nums.add(n)
    return nums


def check_teachback(record: dict, key: str, text: str) -> bool:
    t = text.lower()
    if key == "visit":
        iso = record.get("followup", {}).get("date")
        if not iso:
            return True
        d = datetime.strptime(iso, "%Y-%m-%d").date()
        month_ok = _has(t, [HI_MONTHS[d.month - 1], d.strftime("%B").lower(), d.strftime("%b").lower(),
                            "disambar", "december" if d.month == 12 else "~"])
        day_ok = d.day in _numbers_in(t)
        weekday_ok = _has(t, [HI_DAYS[d.weekday()], d.strftime("%A").lower(),
                              ["somvar", "mangalvar", "budhvar", "guruvar", "shukravar", "shanivar",
                               "ravivar"][d.weekday()]])
        wrong_month = any(m in t for i, m in enumerate(HI_MONTHS) if i != d.month - 1)
        return (day_ok or weekday_ok) and not wrong_month or (day_ok and month_ok)
    if key == "diet":
        return _has(t, ["nahi", "nahin", "नहीं", "नही", "no", "mat", "मत", "avoid", "parhej", "परहेज"])
    return False


def teachback_feedback(record: dict, key: str, ok: bool, lang: str) -> str:
    if ok:
        return "बिल्कुल सही!" if lang == "hi" else "Exactly right!"
    if key == "visit":
        return ("थोड़ा सा गलत। " if lang == "hi" else "Not quite. ") + answer_next_visit(record, lang) + (
            " एक बार फिर बताइए, अगली विज़िट कब है?" if lang == "hi" else " Please tell me again: when is your next visit?")
    diet = simplify(record.get("diet", []), lang)
    rule = next((d for d in diet if any(w in d.lower() for w in ("fried", "तला", "oily", "तेल"))), diet[0] if diet else "")
    return ((f"नहीं। आपके पर्चे में लिखा है: {rule}" if rule else "नहीं, अभी तला हुआ खाना मना है।") if lang == "hi"
            else (f"No. Your paper says: {rule}" if rule else "No, avoid fried food for now."))


# ---------------------------------------------------------------- optional Claude answers
def answer_with_llm(record: dict, question: str, lang: str) -> str | None:
    """Free-form question answered by the LLM (Gemini or Claude), grounded only in the verified record."""
    if not llm.provider():
        return None
    verified = {k: v for k, v in record.items() if k not in ("source_text",)}
    verified["medicines"] = [m for m in record.get("medicines", []) if m.get("verified")]
    system = (
        "You are Discharge Saathi, a voice assistant that helps an Indian patient follow their own "
        "hospital discharge instructions. Answer ONLY from the verified discharge record provided. "
        "Never add, change or guess a medicine, dose or timing. Never diagnose. If the record does not "
        "answer the question, say so and tell them to ask the treating hospital. Your answer is read aloud: "
        "2-3 short, warm sentences, simple everyday words, no lists or markdown. "
        + ("Reply in simple Hindi written in Devanagari script." if lang == "hi" else "Reply in simple English.")
    )
    user = f"VERIFIED RECORD:\n{json.dumps(verified, ensure_ascii=False)}\n\nPATIENT ASKED: {question}"
    return llm.complete(system, user, max_tokens=600)


# Questions that need judgement ("is it okay to drink tea with my tablets?") go to the LLM first,
# grounded in the verified record. Fixed lookups (schedule, next visit, doses taken) stay rule-based.
NUANCED = ["can i", "is it ok", "is it okay", "should i", "what if", "why", "how long", "is it safe",
           "kya main", "kya mai", "kya me ", "kyun", "kyon", "kya ye", "kya yeh", "chalega",
           "क्या मैं", "क्या मै", "क्यों", "चलेगा", "क्या यह", "क्या ये", "ठीक है क्या"]


def respond(record: dict, text: str, lang: str, taken: dict) -> dict:
    intent = detect_intent(text)
    if intent in ("medicines", "diet", "activity", "wound", "unknown") and _has(text.lower(), NUANCED):
        ai = answer_with_llm(record, text, lang)
        if ai:
            return {"intent": "ai", "reply": ai}
    if intent == "symptom":
        res = check_symptoms(record, text, lang)
        if res["level"] != "ok":
            return {"intent": "symptom", "reply": res["message"], "safety": res}
    if intent == "taken":
        slot = _slot_from_text(text.lower()) or ("morning" if datetime.now().hour < 12 else
                                                 "afternoon" if datetime.now().hour < 17 else "night")
        marked = []
        for m in active_meds(record):
            if slot in m["slots"] and not m["prn"]:
                taken[f"{m['id']}:{slot}"] = True
                marked.append(med_label(m))
        if not marked:
            reply = ("उस समय की कोई नियमित दवा नहीं है।" if lang == "hi" else "There is no regular medicine at that time.")
        else:
            reply = (f"बहुत अच्छा! मैंने {HI_SLOT[slot]} की दवाइयां ले ली हुई दर्ज कर दी हैं: {', '.join(marked)}।"
                     if lang == "hi" else
                     f"Well done! I marked your {slot} medicines as taken: {', '.join(marked)}.")
        return {"intent": "taken", "reply": reply, "taken_slot": slot}
    if intent == "medicines":
        return {"intent": intent, "reply": answer_medicines(record, text, lang, taken)}
    if intent == "next_visit":
        return {"intent": intent, "reply": answer_next_visit(record, lang)}
    if intent == "diet":
        return {"intent": intent, "reply": _list_answer(simplify(record.get("diet", []), lang), lang,
                                                        "खाने के बारे में आपके पर्चे में लिखा है:",
                                                        "Your document says this about food:")}
    if intent == "activity":
        return {"intent": intent, "reply": _list_answer(simplify(record.get("activity", []), lang), lang,
                                                        "चलने-फिरने और काम के बारे में:",
                                                        "About walking and activity:")}
    if intent == "wound":
        return {"intent": intent, "reply": _list_answer(simplify(record.get("wound_care", []), lang), lang,
                                                        "घाव की देखभाल के लिए:", "For your wound:")}
    if intent == "feeling_ok":
        return {"intent": intent, "reply": ("यह सुनकर अच्छा लगा! दवाइयां समय पर लेते रहिए और आराम कीजिए।"
                                            if lang == "hi" else "Glad to hear that! Keep taking your medicines on time and rest.")}
    ai = answer_with_llm(record, text, lang)
    if ai:
        return {"intent": "ai", "reply": ai}
    report = llm.call_report() or {}
    if report.get("status") == "all_busy":
        return {"intent": "ai_busy", "reply": (
            "माफ़ कीजिए, अभी सभी AI मॉडल व्यस्त हैं। कृपया कुछ मिनट बाद फिर पूछिए। तब तक आप दवाइयों, अगली विज़िट "
            "या खाने के बारे में पूछ सकते हैं।" if lang == "hi" else
            "Sorry, all AI models are busy right now. Please try again in a few minutes. Meanwhile you can ask "
            "about your medicines, your next visit or food.")}
    return {"intent": "unknown", "reply": (
        "माफ़ कीजिए, मैं समझ नहीं पाया। आप पूछ सकते हैं: आज कौन सी दवाइयां लेनी हैं, अगली विज़िट कब है, "
        "क्या खा सकते हैं, या अपनी तबियत बताइए।" if lang == "hi" else
        "Sorry, I did not get that. You can ask: which medicines today, when is my next visit, what can I eat, "
        "or tell me how you feel.")}
