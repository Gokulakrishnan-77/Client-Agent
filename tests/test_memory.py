"""Step 1 tests for ClinicMemoryManager (retain, recall, reflect, doctor corrections)."""

from backend.memory import ClinicMemoryManager


def test_memory_retain_recall_reflect_and_corrections():
    mgr = ClinicMemoryManager(use_fallback=True)
    assert mgr.mode == "local_fallback"

    # Retain a visit for a synthetic diabetic patient
    res = mgr.retain_visit(
        patient_id="p001",
        patient_name="Ramesh Kulkarni",
        visit={
            "visit_date": "2026-08-15",
            "complaints": ["Fatigue", "Nausea after Metformin"],
            "diagnosis": "Type 2 Diabetes Mellitus",
            "medicines": ["Metformin 500mg BD"],
            "reactions": ["Metformin: GI nausea/vomiting"],
            "tests_ordered": [{"name": "HbA1c", "status": "pending"}],
            "follow_up": {"due_date": "2026-09-15", "status": "missed", "notes": "Review HbA1c"},
            "preferences": ["Prefers Marathi explanations"],
        },
    )
    assert res["status"] == "retained"
    assert res["bank_id"] == "patient-p001"

    # Recall patient context
    recalled = mgr.recall_patient_context("p001", "Metformin nausea HbA1c")
    assert len(recalled) >= 1
    assert "Metformin" in recalled[0].text
    assert recalled[0].source == "Visit 15 Aug 2026"

    # Reflect
    ref = mgr.reflect_patient_summary("p001", "Summarize reactions and pending tests")
    assert "Metformin" in ref["text"]

    # Doctor correction flow
    corr_res = mgr.retain_doctor_correction(
        doctor_id="dr-sharma",
        original_suggestion="Continue Metformin 500mg BD",
        corrected_text="Switch to extended-release Metformin XR 500mg after dinner or consider DPP-4i if GI intolerance persists",
        context_note="Diabetic patient with Metformin nausea",
    )
    assert corr_res["status"] == "retained"
    assert corr_res["bank_id"] == "doctor-dr-sharma"

    style = mgr.recall_doctor_style("dr-sharma", "Metformin nausea")
    assert len(style) == 1
    assert "Metformin XR" in style[0].text
