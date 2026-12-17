"""
Authentication & Session Management for Clinic Continuity Agent.

Provides:
- PBKDF2-HMAC-SHA256 password hashing with per-user salt (stdlib, zero native deps)
- HS256 JWT creation & verification
- httpOnly cookie session helpers (supports cross-origin Vercel -> Render HTTPS
  with SameSite=None; Secure, and localhost HTTP with SameSite=Lax)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request, Response

USERS_PATH = Path(__file__).resolve().parent.parent / "data" / "users.json"
COOKIE_NAME = "cca_session"
JWT_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days


def _jwt_secret() -> bytes:
    return (os.getenv("JWT_SECRET") or os.getenv("HINDSIGHT_API_KEY") or "dev-clinic-continuity-secret-change-me").encode("utf-8")


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or uuid.uuid4().hex
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if "$" not in stored_hash:
        return False
    salt, expected_hex = stored_hash.split("$", 1)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return hmac.compare_digest(dk.hex(), expected_hex)


def create_jwt(payload: dict[str, Any]) -> str:
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    now = int(time.time())
    body_dict = {**payload, "iat": now, "exp": now + JWT_TTL_SECONDS}
    body = _b64url_encode(json.dumps(body_dict, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header}.{body}".encode("ascii")
    sig = _b64url_encode(hmac.new(_jwt_secret(), signing_input, hashlib.sha256).digest())
    return f"{header}.{body}.{sig}"


def decode_jwt(token: str) -> dict[str, Any] | None:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        header_b64, body_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{body_b64}".encode("ascii")
        expected_sig = _b64url_encode(hmac.new(_jwt_secret(), signing_input, hashlib.sha256).digest())
        if not hmac.compare_digest(sig_b64, expected_sig):
            return None
        payload = json.loads(_b64url_decode(body_b64).decode("utf-8"))
        if payload.get("exp", 0) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def _load_users() -> list[dict[str, Any]]:
    if not USERS_PATH.exists():
        # Pre-seed a demo doctor account for quick testing
        demo = {
            "id": "u-demo",
            "name": "Dr. Ananya Sharma",
            "email": "doctor@clinic.demo",
            "doctor_id": "dr-sharma",
            "password_hash": hash_password("clinic123"),
        }
        USERS_PATH.parent.mkdir(parents=True, exist_ok=True)
        USERS_PATH.write_text(json.dumps([demo], indent=2), encoding="utf-8")
        return [demo]
    return json.loads(USERS_PATH.read_text(encoding="utf-8"))


def _save_users(users: list[dict[str, Any]]) -> None:
    USERS_PATH.parent.mkdir(parents=True, exist_ok=True)
    USERS_PATH.write_text(json.dumps(users, indent=2), encoding="utf-8")


def register_user(name: str, email: str, password: str) -> dict[str, Any]:
    name = name.strip()
    email_norm = email.strip().lower()
    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Name must be at least 2 characters.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email_norm):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")

    users = _load_users()
    if any(u["email"] == email_norm for u in users):
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "doctor"
    user = {
        "id": f"u-{uuid.uuid4().hex[:8]}",
        "name": name,
        "email": email_norm,
        "doctor_id": f"dr-{slug[:18]}",
        "password_hash": hash_password(password),
    }
    users.append(user)
    _save_users(users)
    return {k: v for k, v in user.items() if k != "password_hash"}


def authenticate_user(email: str, password: str) -> dict[str, Any]:
    email_norm = email.strip().lower()
    users = _load_users()
    for u in users:
        if u["email"] == email_norm and verify_password(password, u["password_hash"]):
            return {k: v for k, v in u.items() if k != "password_hash"}
    raise HTTPException(status_code=401, detail="Invalid email or password.")


def set_session_cookie(response: Response, request: Request, user: dict[str, Any]) -> str:
    token = create_jwt({"sub": user["id"], "name": user["name"], "email": user["email"], "doctor_id": user["doctor_id"]})
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        max_age=JWT_TTL_SECONDS,
        samesite="none" if is_https else "lax",
        secure=is_https,
        path="/",
    )
    return token


def clear_session_cookie(response: Response, request: Request) -> None:
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.delete_cookie(
        key=COOKIE_NAME,
        samesite="none" if is_https else "lax",
        secure=is_https,
        path="/",
    )


def get_current_user(request: Request) -> dict[str, Any] | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
    if not token:
        return None
    payload = decode_jwt(token)
    if not payload:
        return None
    return {
        "id": payload["sub"],
        "name": payload["name"],
        "email": payload["email"],
        "doctor_id": payload.get("doctor_id", "dr-sharma"),
    }


def require_user(request: Request) -> dict[str, Any]:
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user
