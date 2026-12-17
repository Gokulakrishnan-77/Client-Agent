"""API tests for health and empty-by-default patient store."""

from fastapi.testclient import TestClient

from backend.app import app

client = TestClient(app)


def test_health_and_empty_patients():
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    plist = client.get("/api/patients")
    assert plist.status_code == 200
    assert isinstance(plist.json(), list)
