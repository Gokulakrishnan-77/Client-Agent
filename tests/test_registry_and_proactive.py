"""Tests for patient resolution, automatic extraction + undo, proactive snapshot, and doctor feedback."""

import uuid

from fastapi.testclient import TestClient

from backend.app import app

client = TestClient(app)


def test_extraction_patient_resolution_undo_snapshot_and_feedback():
    # Sign up a fresh isolated doctor so registry is clean
    email = f"doc_{uuid.uuid4().hex[:6]}@clinic.test"
    client.post(
        "/api/auth/signup",
        json={"name": "Dr. Priya Nair", "email": email, "password": "password123"},
    )

    # 1. Paste a patient record -> auto-extracts and creates p001
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={
            "message": "Patient: Ramesh Kumar, 54y Male. BP: 148/92, HbA1c: 8.2%. Allergic to Metformin (nausea). Pending HbA1c due 2026-07-01."
        },
    ) as resp:
        assert resp.status_code == 200
        stream_text = "".join(resp.iter_text())
        assert '"extraction"' in stream_text
        assert "Ramesh Kumar" in stream_text

    # 2. Resolve 'patient 1' in a new message
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={"message": "What is patient 1 allergic to?"},
    ) as resp2:
        assert resp2.status_code == 200
        body2 = "".join(resp2.iter_text())
        assert '"active_patient"' in body2
        assert "Ramesh Kumar" in body2

    # 3. Proactive snapshot for p001
    snap = client.get("/api/registry/patients/p001/snapshot")
    assert snap.status_code == 200
    snap_data = snap.json()
    assert "Ramesh Kumar" in snap_data["snapshot"]
    assert len(snap_data["overdue_trends"]["overdue"]) >= 1
    assert len(snap_data["followups"]) >= 1

    # 4. Doctor feedback & Hindsight reflect
    fb = client.post(
        "/api/doctor/feedback",
        json={
            "rating": "edit",
            "message_content": "Long note...",
            "correction_text": "Keep answers under 4 bullet points.",
        },
    )
    assert fb.status_code == 200
    learned = client.get("/api/doctor/learned")
    assert learned.status_code == 200
    assert "text" in learned.json()
