"""Verification tests for the 4 redesigned Memory Panel & bug-fix cases."""

import uuid

from fastapi.testclient import TestClient

from backend.app import app

client = TestClient(app)


def test_four_demo_verification_cases():
    email = f"verify_{uuid.uuid4().hex[:6]}@clinic.test"
    client.post(
        "/api/auth/signup",
        json={"name": "Dr. Kavita Rao", "email": email, "password": "password123"},
    )
    client.post("/api/demo/seed")

    # Case 1: Plain question -> nothing saved, no extraction event
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={"message": "what are the patient name", "active_patient_id": "p001"},
    ) as r1:
        assert r1.status_code == 200
        body1 = "".join(r1.iter_text())
        assert '"extraction"' not in body1

    # Case 2: Paste a new visit note -> facts saved and extraction event has undo_token
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={
            "message": "Patient: Ramesh Kumar (p001). New visit today: BP: 138/84, fasting glucose: 142 mg/dL. Continued Glimepiride 1mg OD.",
            "active_patient_id": "p001",
        },
    ) as r2:
        assert r2.status_code == 200
        body2 = "".join(r2.iter_text())
        assert '"extraction"' in body2
        assert '"undo_token"' in body2

    # Case 3: Open patient p001 -> panel shows metformin intolerance, pending HbA1c, no contradiction with snapshot
    panel = client.get("/api/registry/patients/p001/memory-panel")
    assert panel.status_code == 200
    pdata = panel.json()
    allergies_str = " ".join(pdata["patient"]["allergies"]).lower()
    pending_str = " ".join(p["item"] for p in pdata["patient"]["pending_items"]).lower()
    assert "metformin" in allergies_str
    assert "intolerance" in allergies_str
    assert "hba1c" in pending_str

    snap = client.get("/api/registry/patients/p001/snapshot")
    assert snap.status_code == 200
    sdata = snap.json()
    assert len(sdata["overdue_trends"]["overdue"]) >= 1
    assert "pending/overdue: none recorded" not in sdata["snapshot"].lower()

    # Case 4: Refresh insights -> clean text, <=3 bullets per section, no # or * symbols
    learned = client.get("/api/doctor/learned?patient_id=p001")
    assert learned.status_code == 200
    ldata = learned.json()
    assert len(ldata["doctor_bullets"]) <= 3
    assert len(ldata["patient_bullets"]) <= 3
    for b in ldata["doctor_bullets"] + ldata["patient_bullets"]:
        assert "#" not in b
        assert "*" not in b
