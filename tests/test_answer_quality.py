"""Verification tests for the 6 answer-quality and data-cleanliness cases."""

import json
import uuid

from fastapi.testclient import TestClient

from backend.app import app

client = TestClient(app)


def _extract_tokens(sse_text: str) -> str:
    parts = []
    for line in sse_text.splitlines():
        if line.startswith("data: "):
            try:
                obj = json.loads(line[6:])
                if "token" in obj:
                    parts.append(obj["token"])
            except Exception:
                pass
    return "".join(parts).strip()


def _extract_done(sse_text: str) -> dict:
    for line in sse_text.splitlines():
        if line.startswith("data: "):
            try:
                obj = json.loads(line[6:])
                if obj.get("done"):
                    return obj
            except Exception:
                pass
    return {}


def test_six_answer_quality_cases():
    email = f"aq_{uuid.uuid4().hex[:6]}@clinic.test"
    client.post(
        "/api/auth/signup",
        json={"name": "Dr. Meera Iyer", "email": email, "password": "password123"},
    )
    reload_resp = client.post("/api/demo/reset-reload")
    assert reload_resp.status_code == 200

    # Test 1: "What is patient 1 name" -> "Ramesh Kumar (p001)." One line.
    with client.stream("POST", "/api/chat/stream", json={"message": "What is patient 1 name"}) as r1:
        ans1 = _extract_tokens("".join(r1.iter_text()))
    assert ans1 == "Ramesh Kumar (p001)."
    assert "Involving:" not in ans1 and "Where:" not in ans1 and "2026-12-17" not in ans1

    # Test 2: Discuss Lakshmi Devi, then "Will she be able to do any exercise" in the SAME conversation
    with client.stream("POST", "/api/chat/stream", json={"message": "What is Lakshmi Devi's age?"}) as r_ctx:
        done_ctx = _extract_done("".join(r_ctx.iter_text()))
    conv_id = done_ctx.get("conversation_id")
    assert conv_id

    with client.stream("POST", "/api/chat/stream", json={"conversation_id": conv_id, "message": "Will she be able to do any exercise"}) as r2:
        ans2 = _extract_tokens("".join(r2.iter_text()))
    ans2_l = ans2.lower()
    assert "metformin" not in ans2_l
    assert "Involving:" not in ans2 and "Where:" not in ans2 and "2026-12-17" not in ans2
    assert any(k in ans2_l for k in ("exercise", "salbutamol", "tsh", "asthma", "hypothyroidism"))

    # Test 3: "Is Ramesh allergic to anything"
    with client.stream("POST", "/api/chat/stream", json={"message": "Is Ramesh allergic to anything"}) as r3:
        ans3 = _extract_tokens("".join(r3.iter_text()))
    assert "no known allergies" in ans3.lower()
    assert "metformin" in ans3.lower() and "nausea" in ans3.lower()
    assert "9 apr 2026" in ans3.lower()
    assert "side effect" in ans3.lower()
    assert "Involving:" not in ans3 and "Where:" not in ans3 and "2026-12-17" not in ans3

    # Test 4: "Which patients are overdue for tests"
    with client.stream("POST", "/api/chat/stream", json={"message": "Which patients are overdue for tests"}) as r4:
        ans4 = _extract_tokens("".join(r4.iter_text()))
    assert "Ramesh Kumar" in ans4 and "HbA1c" in ans4
    assert "15 Jul 2026" in ans4
    assert "2026-12-17" not in ans4

    # Test 6: Patient p002 recall contains no metformin memory
    p2_panel = client.get("/api/registry/patients/p002/memory-panel")
    assert p2_panel.status_code == 200
    p2_text = json.dumps(p2_panel.json()).lower()
    assert "metformin" not in p2_text

    # Test 7: Exact bug repro — with p001 active, ask "Is Patient 2 speak tamil"
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={"message": "Is Patient 2 speak tamil", "active_patient_id": "p001"},
    ) as r7:
        raw_sse = "".join(r7.iter_text())
        ans7 = _extract_tokens(raw_sse)
        done7 = _extract_done(raw_sse)
    assert done7.get("active_patient", {}).get("id") == "p002"
    ans7_l = ans7.lower()
    assert "ramesh" not in ans7_l
    assert "p001" not in ans7_l
    assert "2026-12-17" not in ans7_l and "17 dec 2026" not in ans7_l
    assert "english" in ans7_l and "hindi" in ans7_l
    assert ("no" in ans7_l or "lakshmi" in ans7_l)

    # Test 8: Missing patient ID ("patient 99") must say not found, never fall back to p001
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={"message": "What is patient 99 age?", "active_patient_id": "p001"},
    ) as r8:
        ans8 = _extract_tokens("".join(r8.iter_text()))
    assert "not found" in ans8.lower()
    assert "ramesh" not in ans8.lower()

    # Test 9: Multi-patient note splits cleanly into separate patients, and /api/health exposes error fields
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={
            "message": (
                "Patient: Sita Verma (p010), 40y Female. Visit 2026-05-01: BP: 120/80, prefers Kannada.\n"
                "Patient: Mohan Das (p011), 50y Male. Visit 2026-05-02: HbA1c: 7.4%, prefers Odia."
            )
        },
    ) as r9:
        raw9 = "".join(r9.iter_text())
        assert '"extraction"' in raw9
    assert "Sita Verma" in json.dumps(client.get("/api/registry/patients/p010/memory-panel").json())
    assert "Mohan Das" in json.dumps(client.get("/api/registry/patients/p011/memory-panel").json())

    h = client.get("/api/health").json()
    assert "memory_mode" in h
    assert "last_hindsight_error" in h
    assert "last_groq_error" in h
