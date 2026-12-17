"""Tests for deterministic clinical tools and 'not found in records' safety behavior."""

from backend.llm import ClinicLLM
from backend.tools import check_interaction, detect_gaps_from_memories, lab_range_check


def test_check_interaction_known_and_unknown():
    hit = check_interaction("Telmisartan 40mg OD", "Ibuprofen 400mg SOS")
    assert hit["has_interaction"] is True
    assert hit["severity"] == "major"
    assert "check_interaction" in hit["source"]

    safe = check_interaction("Levothyroxine 50mcg", "Salbutamol")
    assert safe["has_interaction"] is False


def test_lab_range_check_all_supported_tests():
    hba1c = lab_range_check("HbA1c", "8.4%")
    assert hba1c["abnormal"] is True
    assert hba1c["status"] == "high"

    bp = lab_range_check("BP", "146/92 mmHg")
    assert bp["abnormal"] is True
    assert bp["status"] == "high"

    creat = lab_range_check("creatinine", "1.6 mg/dL")
    assert creat["abnormal"] is True

    fpg = lab_range_check("fasting glucose", "92 mg/dL")
    assert fpg["abnormal"] is False
    assert fpg["status"] == "normal"

    tsh = lab_range_check("TSH", "11.2 mIU/L")
    assert tsh["abnormal"] is True
    assert tsh["status"] == "critical_high"

    unknown = lab_range_check("Vitamin B99", "100")
    assert unknown["status"] == "unknown"
    assert unknown["reference"] == "not found in records"


def test_not_found_in_records_behavior():
    llm = ClinicLLM(api_key="")
    patient = {"id": "p999", "name": "Test Patient", "age": 40, "gender": "Female", "conditions": [], "current_medications": []}

    # Memory OFF -> must explicitly say 'not found in records'
    off_res = llm.generate_pre_visit_brief(patient, [], [], [], memory_on=False)
    assert "not found in records" in off_res["brief"].lower()

    # Memory ON but empty -> must explicitly say 'not found in records'
    empty_res = llm.generate_pre_visit_brief(patient, [], [], [], memory_on=True)
    assert "not found in records" in empty_res["brief"].lower()


def test_detect_gaps_from_memories():
    memories = [
        {
            "source": "Visit 2026-06-12",
            "text": (
                "Visit Date: 2026-06-12\n"
                "Adverse Drug Reactions / Allergies: Metformin caused severe nausea\n"
                "Lab Results: fasting glucose: 156 mg/dL, BP: 134/86 mmHg\n"
                "Tests Ordered: HbA1c (status: pending)\n"
                "Follow-up Plan: due 2026-09-12 (status: missed) - Repeat HbA1c"
            ),
        }
    ]
    flags = detect_gaps_from_memories(memories)
    types = {f["type"] for f in flags}
    assert "drug_reaction" in types
    assert "missed_followup" in types
    assert "pending_test" in types
    assert "abnormal_lab" in types
    assert all(f["source"] for f in flags)
