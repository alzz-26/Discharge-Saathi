"""Fictional demo discharge summary used for the hackathon demo.

All names, numbers and the hospital are invented. The medicines and instructions
are typical examples for a gallbladder surgery discharge and are NOT medical advice.
"""

SAMPLE_DISCHARGE_TEXT = """CITY CARE HOSPITAL, BHUBANESWAR (DEMO - FICTIONAL)
DISCHARGE SUMMARY

Patient Name: Ramesh Kumar
Age/Sex: 62 / Male
Date of Admission: 24-11-2026
Date of Discharge: 28-11-2026
Diagnosis: Acute calculous cholecystitis (gallbladder stones with infection)
Procedure: Laparoscopic cholecystectomy (gallbladder removal) on 25-11-2026
Treating Doctor: Dr. A. Mishra, General Surgery
Hospital Helpline: 0674-2300000

MEDICATIONS ON DISCHARGE:
1. Tab. Amoxicillin-Clavulanate 625 mg - 1 tablet twice daily after food (morning and night) - 5 days
2. Tab. Paracetamol 650 mg - 1 tablet three times daily after food, only if pain or fever - 5 days
3. Tab. Pantoprazole 40 mg - 1 tablet once daily before breakfast - 14 days
4. Syp. Lactulose 15 ml - at bedtime - 7 days
5. Tab. Metoclopramide 10 mg - as directed

DIET:
- Light, low-fat diet for 2 weeks.
- Avoid fried, oily and spicy food.
- Drink 8 to 10 glasses of water daily.

WOUND CARE:
- Keep the wound dressing clean and dry.
- Do not remove the dressing until the follow-up visit.
- You may bathe after 3 days, keeping the dressing covered.

ACTIVITY:
- Walking at home is encouraged, several times a day.
- Do not lift weights over 5 kg for 4 weeks.
- No driving for 1 week.

FOLLOW-UP:
Review in General Surgery OPD on 05-12-2026 at 10:00 AM for stitch check.
Bring this discharge summary and all reports.

WARNING SIGNS - CONTACT THE HOSPITAL IMMEDIATELY OR GO TO EMERGENCY IF:
- Fever above 101 F (38.3 C)
- Increasing pain, redness, swelling or pus from the wound
- Yellowing of eyes or skin
- Vomiting that does not stop
- Severe pain or swelling in the abdomen
- Difficulty breathing or chest pain
"""


# Sample 2: different hospital, different layout, doctor's abbreviations (OD, BD, HS, 1-0-1, SOS).
SAMPLE_CARDIAC_TEXT = """SHREE NARAYAN HEART CENTRE, PATNA (DEMO - FICTIONAL)
Discharge Card - Department of Cardiology

Name: Sunita Devi
Age: 58 years, Female
DOA: 26/11/2026        DOD: 29/11/2026
Diagnosis: Coronary artery disease, single-vessel
Procedure: Coronary angioplasty with stent (PTCA) via right wrist on 27/11/2026
Consultant: Dr. R. K. Sinha, Cardiologist
Emergency Contact: 0612-2200000

DISCHARGE MEDICATIONS:
1) Tab Aspirin 75 mg - 1 tab OD after lunch - 12 months
2) Tab Clopidogrel 75 mg - 1 tab OD after lunch - 12 months
3) Tab Atorvastatin 40 mg - 1 tab HS - 3 months
4) Tab Metoprolol 25 mg - 1-0-1 after food - 3 months
5) Tab Sorbitrate 5 mg - 1 tab SOS under the tongue if chest pain - 1 month

DIETARY ADVICE:
- Low salt, low fat diet.
- Avoid fried and oily food, pickles and papad.
- Eat fruits, vegetables and whole grains.

WRIST SITE CARE:
- Keep the wrist bandage dry for 2 days.
- Do not lift anything heavy with the right hand for 1 week.

PHYSICAL ACTIVITY:
- Walk 10 to 15 minutes twice a day, increase slowly.
- No heavy exercise for 4 weeks.

NEXT REVIEW: Cardiology OPD on 07/12/2026 at 11:30 AM. Bring this card and ECG reports.

WHEN TO SEEK EMERGENCY CARE:
- Chest pain or pressure lasting more than 5 minutes
- Breathlessness or sweating
- Bleeding, swelling or a lump at the wrist site
- Black stools or blood in urine
- Fainting or a very fast heartbeat
"""

# Sample 3: a short clinic prescription, given to the app as a PHONE PHOTO (goes through OCR).
SAMPLE_PNEUMONIA_TEXT = """CITY CARE CLINIC, INDORE (DEMO - FICTIONAL)
DISCHARGE SUMMARY

Patient Name: Mohammed Irfan
Age/Sex: 47 / Male
Date of Discharge: 30-11-2026
Diagnosis: Community-acquired pneumonia; Type 2 diabetes
Treating Doctor: Dr. S. Khan, General Medicine
Hospital Helpline: 0731-2500000

MEDICATIONS ON DISCHARGE:
1. Tab. Azithromycin 500 mg - 1 tablet once daily after food - 3 days
2. Tab. Paracetamol 500 mg - 1 tablet SOS if fever - 5 days
3. Syp. Ambroxol 10 ml - three times daily after food - 5 days
4. Tab. Metformin 500 mg - 1-0-1 after food - continue
5. Inj. Insulin - as advised

DIET:
- Drink plenty of warm fluids.
- Avoid sweets, sugary drinks, fried and oily food.

ACTIVITY:
- Rest at home for 1 week.
- Do breathing exercises 3 times a day.

FOLLOW-UP:
Review in Medicine OPD on 08-12-2026 at 10:00 AM with a chest X-ray.

WARNING SIGNS - RETURN TO HOSPITAL IMMEDIATELY IF:
- Breathlessness or fast breathing
- Fever above 101 F for more than 3 days
- Blood in sputum
- Chest pain
- Confusion or fainting
"""

SAMPLES = {
    1: {"title": "Surgery discharge (PDF)", "patient": "Ramesh Kumar, 62", "kind": "pdf", "text": SAMPLE_DISCHARGE_TEXT,
        "note": "Gallbladder surgery; one medicine written 'as directed'"},
    2: {"title": "Heart patient card (PDF, abbreviations)", "patient": "Sunita Devi, 58", "kind": "pdf",
        "text": SAMPLE_CARDIAC_TEXT, "note": "Angioplasty; OD / BD / HS / 1-0-1 / SOS"},
    3: {"title": "Clinic prescription (phone photo)", "patient": "Mohammed Irfan, 47", "kind": "photo",
        "text": SAMPLE_PNEUMONIA_TEXT, "note": "Pneumonia + diabetes; read by OCR; insulin 'as advised'"},
}
