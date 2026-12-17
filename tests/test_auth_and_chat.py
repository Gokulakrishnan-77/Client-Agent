"""Tests for JWT httpOnly cookie auth and ChatGPT-style streaming chat endpoints."""

import uuid

from fastapi.testclient import TestClient

from backend.app import app

client = TestClient(app)


def test_signup_login_me_and_logout():
    email = f"doc_{uuid.uuid4().hex[:6]}@clinic.test"
    # Signup sets cookie & returns user
    signup = client.post(
        "/api/auth/signup",
        json={"name": "Dr. Vikram Rao", "email": email, "password": "secret123"},
    )
    assert signup.status_code == 200
    assert signup.json()["user"]["email"] == email

    # /api/auth/me works with the httpOnly cookie
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["name"] == "Dr. Vikram Rao"

    # Logout clears session
    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    me_after = client.get("/api/auth/me")
    assert me_after.status_code == 401

    # Login restores session
    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "secret123"},
    )
    assert login.status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_chat_stream_and_conversations():
    # Stream a chat message mentioning p001
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={"message": "Summarize Ramesh Kulkarni (p001) drug reactions."},
    ) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
        assert '"token"' in body
        assert '"done": true' in body

    convs = client.get("/api/conversations")
    assert convs.status_code == 200
    assert len(convs.json()) >= 1
