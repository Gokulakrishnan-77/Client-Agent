"""Tests for Tier 1-5 features: Memory Lens, Worklist, Learning Curve, 15Q Eval, Clinic Insights, Multilingual Message, Audit Log."""

import uuid

from fastapi.testclient import TestClient

from backend.app import app

client = TestClient(app)


def test_tiers_1_to_5_end_to_end():
    email = f"tier_{uuid.uuid4().hex[:6]}@clinic.test"
    client.post(
        "/api/auth/signup",
        json={"name": "Dr. Arjun Reddy", "email": email, "password": "password123"},
    )

    # Demo seed
    seed = client.post("/api/demo/seed")
    assert seed.status_code == 200
    assert seed.json()["count"] == 4

    # Tier 1: Memory Lens compare & Memory Panel
    cmp_res = client.post(
        "/api/chat/compare",
        json={"question": "What caused nausea in Ramesh Kumar?", "patient_id": "p001"},
    )
    assert cmp_res.status_code == 200
    cmp_data = cmp_res.json()
    assert "without_memory" in cmp_data
    assert "with_memory" in cmp_data
    assert len(cmp_data["memory_facts"]) >= 1

    panel = client.get("/api/registry/patients/p001/memory-panel")
    assert panel.status_code == 200
    assert panel.json()["patient"]["id"] == "p001"

    # Tier 2: Replay demo & 15-Question Eval Scorecard
    replay = client.post("/api/metrics/replay-demo")
    assert replay.status_code == 200
    assert len(replay.json()) == 8

    ev = client.post("/api/eval/run")
    assert ev.status_code == 200
    ev_data = ev.json()
    assert ev_data["total_questions"] == 15
    assert ev_data["memory_on_rate"] > ev_data["memory_off_rate"]

    # Tier 3: Worklist & Clinic Insights
    wl = client.get("/api/worklist")
    assert wl.status_code == 200
    assert len(wl.json()) == 4

    ci = client.post("/api/clinic/insights", json={"question": "Which patients are overdue for HbA1c?"})
    assert ci.status_code == 200
    assert ci.json()["overdue_hba1c_count"] >= 1

    # Tier 4: Multilingual Patient Message
    pm = client.post("/api/registry/patients/p002/patient-message", json={"language": "Telugu"})
    assert pm.status_code == 200
    assert pm.json()["language"] == "Telugu"

    # Tier 5: Guideline tool & Audit Log
    gl = client.get("/api/tools/guideline?topic=diabetes")
    assert gl.status_code == 200
    assert gl.json()["found"] is True

    aud = client.get("/api/audit-log")
    assert aud.status_code == 200
