"""Authentication: hashing, setup, login, sessions, protected endpoints."""
from __future__ import annotations

from app.core.security import hash_password, hash_token, new_session_token, verify_password


def test_password_hash_roundtrip():
    stored = hash_password("pass12345")
    assert stored.startswith("pbkdf2$")
    assert verify_password("pass12345", stored) is True
    assert verify_password("wrong-password", stored) is False


def test_password_hash_unique_salt():
    assert hash_password("pass12345") != hash_password("pass12345")


def test_session_token_hash_roundtrip():
    raw, token_hash = new_session_token()
    assert raw != token_hash
    assert hash_token(raw) == token_hash


async def test_setup_login_logout_flow(client):
    # Setup
    resp = await client.post(
        "/api/auth/setup", json={"username": "trader", "password": "long-password-1"}
    )
    assert resp.status_code == 201
    token = resp.json()["token"]
    assert token

    # Duplicate setup rejected
    dup = await client.post(
        "/api/auth/setup", json={"username": "other", "password": "long-password-2"}
    )
    assert dup.status_code == 400

    # Login success
    login = await client.post(
        "/api/auth/login", json={"username": "trader", "password": "long-password-1"}
    )
    assert login.status_code == 200
    assert login.json()["token"]

    # Login wrong password
    bad = await client.post(
        "/api/auth/login", json={"username": "trader", "password": "wrong-password"}
    )
    assert bad.status_code == 401

    # Login unknown user -> same generic error
    unknown = await client.post(
        "/api/auth/login", json={"username": "ghost", "password": "long-password-1"}
    )
    assert unknown.status_code == 401
    assert unknown.json()["detail"] == bad.json()["detail"]

    # me
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["username"] == "trader"

    # auth status shows authenticated
    status = await client.get("/api/auth/status", headers={"Authorization": f"Bearer {token}"})
    assert status.json()["configured"] is True
    assert status.json()["authenticated"] is True

    # logout revokes the session
    out = await client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert out.status_code == 200
    me_after = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_after.status_code == 401


async def test_password_min_length(client):
    resp = await client.post("/api/auth/setup", json={"username": "trader", "password": "short"})
    assert resp.status_code == 422


async def test_protected_endpoint_requires_token(client):
    resp = await client.get("/api/settings")
    assert resp.status_code == 401

    bad_token = await client.get("/api/settings", headers={"Authorization": "Bearer not-a-token"})
    assert bad_token.status_code == 401
