"""End-to-end API tests for FastAPI routes (brief ON/OFF, draft note, doctor corrections)."""

from fastapi.testclient import TestClient

from backend.app import app

client = TestClient(app)


def test_health_and_patients_list():
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    plist = client.get("/api/patients")
    assert plist.status_code == 200
    data = plist.json()
    assert len(data) == 18
    assert data[0]["id"] == "p001"


def test_demo_memory_off_vs_on_and_correction_transfer():
    # 1. Memory OFF -> generic brief, no recalled memories, no gap flags
    off_resp = client.get("/api/patients/p001/brief?memory_on=false")
    assert off_resp.status_code == 200
    off_data = off_resp.json()
    assert off_data["memory_on"] is False
    assert off_data["recalled_memories"] == []
    assert off_data["gap_flags"] == []
    assert "not found in records" in off_data["brief"].lower()

    # 2. Memory ON -> flags Metformin nausea and pending HbA1c
    on_resp = client.get("/api/patients/p001/brief?memory_on=true")
    assert on_resp.status_code == 200
    on_data = on_resp.json()
    assert on_data["memory_on"] is True
    assert len(on_data["recalled_memories"]) >= 1
    flag_details = " ".join(f["detail"] for f in on_data["gap_flags"]).lower()
    assert "metformin" in flag_details
    assert "hba1c" in flag_details

    # 3. Doctor corrects a suggestion
    corr_resp = client.post(
        "/api/doctor/correction",
        json={
            "doctor_id": "dr-sharma",
            "original_suggestion": "Restart Metformin 500mg BD",
            "corrected_text": "Use Sitagliptin 50mg OD instead of Metformin IR in patients with GI nausea",
            "context_note": "Diabetic patient with Metformin intolerance",
        },
    )
    assert corr_resp.status_code == 200

    # 4. Next similar diabetic case (p002) applies the correction when drafting note
    draft_resp = client.post(
        "/api/patients/p002/draft-note",
        json={
            "findings": "Diabetic patient reporting mild nausea after morning Metformin dose.",
            "proposed_meds": ["Sitagliptin 50mg OD"],
            "memory_on": True,
            "doctor_id": "dr-sharma",
        },
    )
    assert draft_resp.status_code == 200
    draft_data = draft_resp.json()
    assert draft_data["applied_style_count"] >= 1
    assert "sitagliptin" in draft_data["draft_note"].lower()
