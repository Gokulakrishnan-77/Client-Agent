"""
Generate 18 realistic synthetic Indian patients with longitudinal visits (3-6 each),
including clinical edge cases:
- Drug reactions (e.g., Metformin GI nausea, ACEi cough)
- Missed follow-ups & pending tests (e.g., overdue HbA1c, missed lipid panel)
- Conflicting notes across visits
- Language & communication preferences

All data is 100% synthetic for hackathon/demo use.
"""

from __future__ import annotations

import json
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def build_patients() -> list[dict]:
    patients = [
        # --- DEMO FEATURED PATIENT (p001): Returning diabetic with Metformin nausea + missed HbA1c ---
        {
            "id": "p001",
            "name": "Ramesh Kulkarni",
            "age": 54,
            "gender": "Male",
            "language_preference": "Marathi",
            "conditions": ["Type 2 Diabetes Mellitus", "Hypertension"],
            "allergies": ["Metformin (severe GI nausea/vomiting)"],
            "current_medications": ["Telmisartan 40mg OD", "Glimepiride 1mg OD"],
            "visits": [
                {
                    "visit_date": "2026-04-10",
                    "complaints": ["Increased thirst", "Fatigue"],
                    "diagnosis": "Type 2 Diabetes Mellitus (newly diagnosed), Essential Hypertension",
                    "medicines": ["Metformin 500mg BD", "Telmisartan 40mg OD"],
                    "reactions": [],
                    "labs": {"HbA1c": "8.4%", "fasting glucose": "178 mg/dL", "BP": "146/92 mmHg", "creatinine": "0.9 mg/dL"},
                    "tests_ordered": [{"name": "HbA1c", "status": "completed"}, {"name": "Lipid Panel", "status": "completed"}],
                    "follow_up": {"due_date": "2026-06-10", "status": "completed", "notes": "Assess Metformin tolerance"},
                    "preferences": ["Prefers explanations in Marathi", "Prefers morning appointments"],
                    "notes": "Started Metformin 500mg BD with meals and lifestyle counseling.",
                },
                {
                    "visit_date": "2026-06-12",
                    "complaints": ["Persistent nausea and upper abdominal discomfort after Metformin", "Dizziness"],
                    "diagnosis": "Type 2 Diabetes Mellitus with Metformin GI intolerance",
                    "medicines": ["Glimepiride 1mg OD", "Telmisartan 40mg OD"],
                    "reactions": ["Metformin caused severe nausea and vomiting; stopped immediate-release Metformin"],
                    "labs": {"fasting glucose": "156 mg/dL", "BP": "134/86 mmHg"},
                    "tests_ordered": [{"name": "HbA1c", "status": "pending"}],
                    "follow_up": {"due_date": "2026-09-12", "status": "missed", "notes": "Repeat HbA1c before review"},
                    "preferences": ["Prefers explanations in Marathi"],
                    "notes": "Discontinued Metformin IR due to nausea. Ordered HbA1c for 3-month check.",
                },
                {
                    "visit_date": "2026-10-05",
                    "complaints": ["Mild morning fatigue", "Missed September follow-up due to family travel"],
                    "diagnosis": "Type 2 Diabetes Mellitus (suboptimal control), Hypertension (improving)",
                    "medicines": ["Glimepiride 1mg OD", "Telmisartan 40mg OD"],
                    "reactions": ["Prior Metformin GI nausea documented"],
                    "labs": {"fasting glucose": "164 mg/dL", "BP": "130/84 mmHg", "creatinine": "1.0 mg/dL"},
                    "tests_ordered": [{"name": "HbA1c", "status": "pending"}],
                    "follow_up": {"due_date": "2026-11-20", "status": "missed", "notes": "Bring HbA1c report"},
                    "preferences": ["Prefers explanations in Marathi"],
                    "notes": "Patient did not complete June HbA1c order; re-ordered HbA1c. Needs gentle glycemic plan without triggering GI nausea.",
                },
            ],
        },
        # --- SIMILAR DIABETIC CASE (p002) for demonstrating doctor correction transfer ---
        {
            "id": "p002",
            "name": "Sunita Deshmukh",
            "age": 49,
            "gender": "Female",
            "language_preference": "Marathi",
            "conditions": ["Type 2 Diabetes Mellitus", "Hypothyroidism"],
            "allergies": [],
            "current_medications": ["Metformin 500mg BD", "Levothyroxine 50mcg OD"],
            "visits": [
                {
                    "visit_date": "2026-05-04",
                    "complaints": ["Weight gain", "Lethargy"],
                    "diagnosis": "Hypothyroidism, Type 2 Diabetes Mellitus",
                    "medicines": ["Levothyroxine 50mcg OD", "Metformin 500mg BD"],
                    "reactions": [],
                    "labs": {"HbA1c": "7.8%", "TSH": "7.4 mIU/L", "fasting glucose": "152 mg/dL"},
                    "tests_ordered": [{"name": "TSH", "status": "completed"}],
                    "follow_up": {"due_date": "2026-08-04", "status": "completed", "notes": "Recheck TSH and sugars"},
                    "preferences": ["Prefers written instructions in Marathi"],
                    "notes": "Take levothyroxine empty stomach 30 min before breakfast.",
                },
                {
                    "visit_date": "2026-08-06",
                    "complaints": ["Mild bloating and nausea after Metformin"],
                    "diagnosis": "Type 2 Diabetes Mellitus, Hypothyroidism (improving)",
                    "medicines": ["Levothyroxine 50mcg OD", "Metformin 500mg BD"],
                    "reactions": ["Mild GI upset with Metformin IR"],
                    "labs": {"TSH": "3.8 mIU/L", "fasting glucose": "141 mg/dL", "BP": "124/80 mmHg"},
                    "tests_ordered": [{"name": "HbA1c", "status": "pending"}],
                    "follow_up": {"due_date": "2026-11-06", "status": "missed", "notes": "Review HbA1c"},
                    "preferences": ["Prefers written instructions in Marathi"],
                    "notes": "TSH normalized. Patient reports mild Metformin nausea.",
                },
                {
                    "visit_date": "2026-11-18",
                    "complaints": ["Continuing mild nausea after morning Metformin dose"],
                    "diagnosis": "Type 2 Diabetes Mellitus with GI intolerance",
                    "medicines": ["Levothyroxine 50mcg OD", "Metformin 500mg BD"],
                    "reactions": ["GI nausea with Metformin IR"],
                    "labs": {"fasting glucose": "148 mg/dL", "BP": "126/82 mmHg"},
                    "tests_ordered": [{"name": "HbA1c", "status": "pending"}],
                    "follow_up": {"due_date": "2026-12-18", "status": "scheduled", "notes": "Review glycemic control"},
                    "preferences": ["Prefers written instructions in Marathi"],
                    "notes": "Awaiting HbA1c.",
                },
            ],
        },
        # --- CONFLICTING NOTES EDGE CASE (p003) ---
        {
            "id": "p003",
            "name": "Arvind Iyer",
            "age": 62,
            "gender": "Male",
            "language_preference": "Tamil",
            "conditions": ["Hypertension", "Type 2 Diabetes Mellitus", "Early CKD"],
            "allergies": ["Enalapril (dry cough)"],
            "current_medications": ["Telmisartan 40mg OD", "Amlodipine 5mg OD", "Glimepiride 2mg OD"],
            "visits": [
                {
                    "visit_date": "2026-03-14",
                    "complaints": ["Dry hacking cough at night"],
                    "diagnosis": "ACE-inhibitor induced cough, Hypertension",
                    "medicines": ["Telmisartan 40mg OD", "Amlodipine 5mg OD"],
                    "reactions": ["Enalapril caused persistent dry cough; switched to Telmisartan"],
                    "labs": {"BP": "148/90 mmHg", "creatinine": "1.1 mg/dL", "HbA1c": "7.2%"},
                    "tests_ordered": [{"name": "Creatinine", "status": "completed"}],
                    "follow_up": {"due_date": "2026-06-14", "status": "completed", "notes": "Check cough resolution"},
                    "preferences": ["Prefers Tamil", "Brings daughter to appointments"],
                    "notes": "Stopped Enalapril permanently.",
                },
                {
                    "visit_date": "2026-06-18",
                    "complaints": ["Knee pain after walking"],
                    "diagnosis": "Osteoarthritis knee, Hypertension",
                    "medicines": ["Telmisartan 40mg OD", "Amlodipine 5mg OD", "Ibuprofen 400mg SOS"],
                    "reactions": [],
                    "labs": {"BP": "132/82 mmHg", "creatinine": "1.3 mg/dL"},
                    "tests_ordered": [{"name": "Creatinine", "status": "completed"}],
                    "follow_up": {"due_date": "2026-09-18", "status": "completed", "notes": "Monitor renal function"},
                    "preferences": ["Prefers Tamil"],
                    "notes": "CONFLICTING NOTE: Locum doctor prescribed Ibuprofen 400mg SOS despite Telmisartan and rising creatinine 1.3 mg/dL.",
                },
                {
                    "visit_date": "2026-09-22",
                    "complaints": ["Pedal edema", "Fatigue"],
                    "diagnosis": "Worsening renal function (creatinine 1.6 mg/dL), Hypertension",
                    "medicines": ["Telmisartan 40mg OD", "Amlodipine 5mg OD", "Glimepiride 2mg OD"],
                    "reactions": ["NSAIDs (Ibuprofen) worsened creatinine on Telmisartan"],
                    "labs": {"BP": "142/88 mmHg", "creatinine": "1.6 mg/dL", "HbA1c": "7.4%"},
                    "tests_ordered": [{"name": "Serum Creatinine & Electrolytes", "status": "pending"}],
                    "follow_up": {"due_date": "2026-10-22", "status": "missed", "notes": "Urgent renal recheck"},
                    "preferences": ["Prefers Tamil"],
                    "notes": "Strictly avoid NSAIDs. Ordered repeat creatinine & potassium.",
                },
            ],
        },
        # --- ASTHMA + BETA-BLOCKER RISK (p004) ---
        {
            "id": "p004",
            "name": "Priya Nair",
            "age": 34,
            "gender": "Female",
            "language_preference": "Malayalam",
            "conditions": ["Bronchial Asthma", "Migraine"],
            "allergies": ["Aspirin (wheezing)"],
            "current_medications": ["Budesonide 200mcg Inhaler BD", "Salbutamol 100mcg PRN"],
            "visits": [
                {
                    "visit_date": "2026-04-20",
                    "complaints": ["Nocturnal wheezing", "Shortness of breath"],
                    "diagnosis": "Moderate Persistent Asthma",
                    "medicines": ["Budesonide 200mcg Inhaler BD", "Salbutamol 100mcg PRN"],
                    "reactions": ["Aspirin triggered bronchospasm in 2024"],
                    "labs": {"BP": "116/74 mmHg"},
                    "tests_ordered": [{"name": "Spirometry", "status": "completed"}],
                    "follow_up": {"due_date": "2026-07-20", "status": "completed", "notes": "Review inhaler technique"},
                    "preferences": ["Prefers Malayalam or English"],
                    "notes": "Demonstrated spacer usage.",
                },
                {
                    "visit_date": "2026-07-22",
                    "complaints": ["Frequent headaches", "Well-controlled asthma"],
                    "diagnosis": "Migraine without aura, Asthma (controlled)",
                    "medicines": ["Budesonide 200mcg Inhaler BD", "Salbutamol 100mcg PRN"],
                    "reactions": [],
                    "labs": {"BP": "118/76 mmHg"},
                    "tests_ordered": [],
                    "follow_up": {"due_date": "2026-10-22", "status": "completed", "notes": "Headache diary review"},
                    "preferences": ["Prefers Malayalam or English"],
                    "notes": "Avoid propranolol for migraine prophylaxis due to asthma.",
                },
                {
                    "visit_date": "2026-10-25",
                    "complaints": ["Mild chest tightness with weather change"],
                    "diagnosis": "Asthma mild flare",
                    "medicines": ["Budesonide 200mcg Inhaler BD", "Salbutamol 100mcg PRN"],
                    "reactions": [],
                    "labs": {"BP": "114/72 mmHg"},
                    "tests_ordered": [{"name": "Peak Flow Monitoring", "status": "pending"}],
                    "follow_up": {"due_date": "2026-11-25", "status": "missed", "notes": "Review peak flow log"},
                    "preferences": ["Prefers Malayalam or English"],
                    "notes": "Advised avoiding dust exposure during Diwali.",
                },
            ],
        },
        # --- THYROID + CALCIUM INTERACTION (p005) ---
        {
            "id": "p005",
            "name": "Meenakshi Joshi",
            "age": 46,
            "gender": "Female",
            "language_preference": "Hindi",
            "conditions": ["Hypothyroidism", "Osteopenia"],
            "allergies": [],
            "current_medications": ["Levothyroxine 75mcg OD", "Calcium Carbonate 500mg OD"],
            "visits": [
                {
                    "visit_date": "2026-03-05",
                    "complaints": ["Cold intolerance", "Hair fall"],
                    "diagnosis": "Primary Hypothyroidism",
                    "medicines": ["Levothyroxine 75mcg OD"],
                    "reactions": [],
                    "labs": {"TSH": "11.2 mIU/L", "BP": "120/78 mmHg"},
                    "tests_ordered": [{"name": "TSH", "status": "completed"}],
                    "follow_up": {"due_date": "2026-06-05", "status": "completed", "notes": "Repeat TSH"},
                    "preferences": ["Prefers Hindi"],
                    "notes": "Started 75mcg Levothyroxine.",
                },
                {
                    "visit_date": "2026-06-08",
                    "complaints": ["Joint aches", "Started OTC calcium with morning tea"],
                    "diagnosis": "Hypothyroidism (inadequately suppressed), Osteopenia",
                    "medicines": ["Levothyroxine 75mcg OD", "Calcium Carbonate 500mg OD"],
                    "reactions": [],
                    "labs": {"TSH": "6.8 mIU/L"},
                    "tests_ordered": [{"name": "TSH", "status": "pending"}],
                    "follow_up": {"due_date": "2026-09-08", "status": "completed", "notes": "Separate calcium and thyroxine by 4 hours"},
                    "preferences": ["Prefers Hindi"],
                    "notes": "Educated patient that calcium carbonate blocks levothyroxine absorption if taken together.",
                },
                {
                    "visit_date": "2026-09-10",
                    "complaints": ["Feeling much more energetic"],
                    "diagnosis": "Hypothyroidism (improving)",
                    "medicines": ["Levothyroxine 75mcg OD", "Calcium Carbonate 500mg OD (evening)"],
                    "reactions": [],
                    "labs": {"TSH": "2.9 mIU/L", "BP": "118/76 mmHg"},
                    "tests_ordered": [{"name": "Vitamin D", "status": "pending"}],
                    "follow_up": {"due_date": "2026-12-10", "status": "scheduled", "notes": "Annual thyroid review"},
                    "preferences": ["Prefers Hindi"],
                    "notes": "TSH normalized after separating calcium to evening.",
                },
            ],
        },
    ]

    # Add 13 more realistic Indian patients (total 18) with varied longitudinal visits
    extra_specs = [
        ("p006", "Vikramaditya Rao", 58, "Male", "Telugu", ["Type 2 Diabetes Mellitus", "Dyslipidemia"], ["Atorvastatin 20mg HS", "Metformin 500mg BD"], "8.1%", "136/84 mmHg", "1.0 mg/dL", "168 mg/dL", None),
        ("p007", "Ananya Chatterjee", 41, "Female", "Bengali", ["Hypothyroidism", "Iron Deficiency Anemia"], ["Levothyroxine 50mcg OD", "Ferrous Sulfate 200mg OD"], None, "114/72 mmHg", "0.8 mg/dL", "92 mg/dL", "5.9 mIU/L"),
        ("p008", "Harpreet Singh", 65, "Male", "Punjabi", ["Hypertension", "Type 2 Diabetes Mellitus"], ["Amlodipine 5mg OD", "Telmisartan 40mg OD", "Metformin 1000mg BD"], "7.5%", "150/94 mmHg", "1.1 mg/dL", "154 mg/dL", None),
        ("p009", "KavitaPatel", 52, "Female", "Gujarati", ["Type 2 Diabetes Mellitus", "Hypertension"], ["Metformin 500mg BD", "Glimepiride 1mg OD", "Amlodipine 5mg OD"], "9.2%", "144/88 mmHg", "1.2 mg/dL", "210 mg/dL", None),
        ("p010", "Suresh Menon", 60, "Male", "Malayalam", ["Hypertension", "Asthma"], ["Amlodipine 10mg OD", "Budesonide 200mcg BD"], None, "138/86 mmHg", "1.0 mg/dL", "96 mg/dL", None),
        ("p011", "Deepika Verma", 37, "Female", "Hindi", ["Bronchial Asthma", "Allergic Rhinitis"], ["Budesonide 200mcg BD", "Montelukast 10mg HS"], None, "112/70 mmHg", "0.7 mg/dL", "88 mg/dL", None),
        ("p012", "Rajeshwar Prasad", 68, "Male", "Hindi", ["Type 2 Diabetes Mellitus", "Hypertension", "CKD Stage 3"], ["Telmisartan 40mg OD", "Linagliptin 5mg OD"], "7.9%", "146/90 mmHg", "1.7 mg/dL", "160 mg/dL", None),
        ("p013", "Lakshmi Narayanan", 55, "Female", "Tamil", ["Hypothyroidism", "Hypertension"], ["Levothyroxine 100mcg OD", "Amlodipine 5mg OD"], None, "136/84 mmHg", "0.9 mg/dL", "98 mg/dL", "4.8 mIU/L"),
        ("p014", "Mohammed Farooq", 48, "Male", "Urdu", ["Type 2 Diabetes Mellitus"], ["Metformin 500mg BD", "Sitagliptin 50mg OD"], "7.1%", "124/78 mmHg", "0.9 mg/dL", "134 mg/dL", None),
        ("p015", "Sneha Kulkarni", 31, "Female", "Marathi", ["Hypothyroidism"], ["Levothyroxine 50mcg OD"], None, "110/70 mmHg", "0.7 mg/dL", "86 mg/dL", "3.2 mIU/L"),
        ("p016", "Prakash Shetty", 59, "Male", "Kannada", ["Hypertension", "Dyslipidemia"], ["Telmisartan 40mg OD", "Simvastatin 20mg HS", "Amlodipine 5mg OD"], None, "140/88 mmHg", "1.0 mg/dL", "102 mg/dL", None),
        ("p017", "Nandini Bose", 44, "Female", "Bengali", ["Bronchial Asthma", "Hypothyroidism"], ["Budesonide 200mcg BD", "Levothyroxine 50mcg OD"], None, "118/76 mmHg", "0.8 mg/dL", "90 mg/dL", "4.1 mIU/L"),
        ("p018", "Karthik Subramanian", 50, "Male", "Tamil", ["Type 2 Diabetes Mellitus", "Hypertension"], ["Metformin 500mg BD", "Telmisartan 40mg OD"], "8.6%", "142/90 mmHg", "1.1 mg/dL", "184 mg/dL", None),
    ]

    for idx, (pid, name, age, gender, lang, conds, meds, hba1c, bp, creat, fpg, tsh) in enumerate(extra_specs):
        # Fix minor typo in p009 name
        if name == "KavitaPatel":
            name = "Kavita Patel"
        labs_v1 = {"BP": bp, "creatinine": creat, "fasting glucose": fpg}
        if hba1c:
            labs_v1["HbA1c"] = hba1c
        if tsh:
            labs_v1["TSH"] = tsh

        missed_fu = idx % 3 == 0
        pending_test = "HbA1c" if "Diabetes" in " ".join(conds) else ("TSH" if "Hypothyroidism" in conds else "Lipid Panel")
        rxn = ["Sulfa drugs (rash)"] if idx == 3 else (["Penicillin (urticaria)"] if idx == 6 else [])

        visits = [
            {
                "visit_date": "2026-03-18",
                "complaints": ["Routine chronic care follow-up"],
                "diagnosis": ", ".join(conds),
                "medicines": meds,
                "reactions": rxn,
                "labs": labs_v1,
                "tests_ordered": [{"name": pending_test, "status": "completed"}],
                "follow_up": {"due_date": "2026-06-18", "status": "completed", "notes": "Medication adherence check"},
                "preferences": [f"Prefers {lang} for explanations"],
                "notes": "Stable on current regimen; reinforced diet and exercise.",
            },
            {
                "visit_date": "2026-06-20",
                "complaints": ["Mild fatigue", "Medication refill"],
                "diagnosis": ", ".join(conds),
                "medicines": meds,
                "reactions": [],
                "labs": {"BP": bp, "fasting glucose": fpg},
                "tests_ordered": [{"name": pending_test, "status": "pending" if missed_fu else "completed"}],
                "follow_up": {
                    "due_date": "2026-09-20",
                    "status": "missed" if missed_fu else "completed",
                    "notes": f"Review {pending_test}",
                },
                "preferences": [f"Prefers {lang} for explanations"],
                "notes": "Ordered routine monitoring labs.",
            },
            {
                "visit_date": "2026-10-12",
                "complaints": ["Follow-up check"],
                "diagnosis": ", ".join(conds),
                "medicines": meds,
                "reactions": [],
                "labs": labs_v1,
                "tests_ordered": [{"name": pending_test, "status": "pending" if missed_fu else "completed"}],
                "follow_up": {"due_date": "2026-12-28", "status": "scheduled", "notes": "Quarterly review"},
                "preferences": [f"Prefers {lang} for explanations"],
                "notes": "Continued current therapy.",
            },
        ]
        patients.append(
            {
                "id": pid,
                "name": name,
                "age": age,
                "gender": gender,
                "language_preference": lang,
                "conditions": conds,
                "allergies": rxn,
                "current_medications": meds,
                "visits": visits,
            }
        )

    return patients


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    patients = build_patients()
    out_path = DATA_DIR / "patients.json"
    out_path.write_text(json.dumps(patients, indent=2), encoding="utf-8")
    print(f"Generated {len(patients)} synthetic patients -> {out_path}")


if __name__ == "__main__":
    main()
