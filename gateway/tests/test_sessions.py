"""JWT validation, refresh rotation, theft detection, and revocation tests."""

from __future__ import annotations

import base64
import json

import jwt
from sqlalchemy import select

from gateway import config, security
from gateway.db import RefreshToken, ensure_utc, make_session_factory


def _register(client, email="sess@example.com", username="SessionUser", password="StrongSessionPass!1"):
    return client.post(
        "/api/auth/register",
        json={
            "email": email,
            "username": username,
            "password": password,
            "password_again": password,
        },
    )


def test_jwt_claims_exclude_private_data_and_rejects_tampered_none_or_expired(
    make_client, fake_clock
) -> None:
    client = make_client()
    assert _register(client).status_code == 201

    access_cookie = client.cookies.get(security.ACCESS_COOKIE)
    assert access_cookie
    claims = jwt.decode(
        access_cookie,
        config.jwt_secret(),
        algorithms=[config.JWT_ALGORITHM],
    )
    assert {"sub", "iat", "exp", "jti", "role", "ver"}.issubset(claims.keys())
    assert "email" not in claims
    assert "password" not in claims

    # Tampered signature rejected
    parts = access_cookie.split(".")
    tampered = f"{parts[0]}.{parts[1]}.tampered_sig"
    c_tamper = make_client()
    c_tamper.cookies.set(security.ACCESS_COOKIE, tampered)
    assert c_tamper.get("/api/me").status_code == 401

    # alg=none rejected
    none_header = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').rstrip(b"=").decode()
    none_token = f"{none_header}.{parts[1]}."
    c_none = make_client()
    c_none.cookies.set(security.ACCESS_COOKIE, none_token)
    assert c_none.get("/api/me").status_code == 401

    # Expired token rejected via FakeClock
    fake_clock.advance((config.ACCESS_MINUTES * 60) + 5)
    assert client.get("/api/me").status_code == 401


def test_refresh_rotation_and_reuse_theft_detection(make_client) -> None:
    client = make_client()
    assert _register(client).status_code == 201

    first_refresh = client.cookies.get(security.REFRESH_COOKIE)
    assert first_refresh

    # Normal rotation issues a new refresh token
    r_refresh = client.post("/api/auth/refresh")
    assert r_refresh.status_code == 200
    second_refresh = client.cookies.get(security.REFRESH_COOKIE)
    assert second_refresh and second_refresh != first_refresh
    assert client.get("/api/me").status_code == 200

    # Reusing the old refresh token triggers theft detection and kills the whole session family
    attacker = make_client()
    attacker.cookies.set(security.REFRESH_COOKIE, first_refresh)
    assert attacker.post("/api/auth/refresh").status_code == 401

    # Both the legitimate client's active access token and rotated refresh token are now revoked
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/auth/refresh").status_code == 401


def test_quiz_routes_use_the_same_access_session_after_refresh(make_client, fake_clock) -> None:
    # Start in the past so the renewed token's issued-at time passes PyJWT's wall-clock check.
    expiry_interval = config.ACCESS_MINUTES * 60 + 5
    fake_clock.advance(-expiry_interval)
    client = make_client()
    quiz_path = "/api/games/quiz/games"
    assert client.post(quiz_path, json={}).status_code == 401
    registered = _register(client)
    assert registered.status_code == 201
    cookies = registered.headers.get_list("set-cookie")
    assert all("httponly" in cookie.lower() for cookie in cookies)
    started = client.post(quiz_path, json={"topic": "History"})
    assert started.status_code == 200

    fake_clock.advance(expiry_interval)
    assert client.post(quiz_path, json={}).status_code == 401
    original_refresh = client.cookies.get(security.REFRESH_COOKIE)
    assert client.post("/api/auth/refresh").status_code == 200
    assert client.cookies.get(security.REFRESH_COOKIE) != original_refresh
    resumed = client.post(quiz_path, json={"topic": "History"})
    assert resumed.status_code == 200
    assert resumed.json()["player_id"] == started.json()["player_id"]


def test_logout_and_logout_all_revoke_sessions_and_cookies_are_safe(make_client) -> None:
    client1 = make_client()
    resp = _register(client1)
    assert resp.status_code == 201

    set_cookies = resp.headers.get_list("set-cookie")
    assert any("HttpOnly" in hdr and "SameSite=lax" in hdr for hdr in set_cookies)
    assert resp.headers.get("cache-control") == "no-store"

    # Second login creates an independent session
    client2 = make_client()
    assert (
        client2.post(
            "/api/auth/login",
            json={"email": "sess@example.com", "password": "StrongSessionPass!1"},
        ).status_code
        == 200
    )

    # Keep copy of client1's access cookie to prove jti revocation even after logout clears cookies
    c1_access = client1.cookies.get(security.ACCESS_COOKIE)
    assert client1.post("/api/auth/logout").status_code == 200
    c1_replay = make_client()
    c1_replay.cookies.set(security.ACCESS_COOKIE, c1_access)
    assert c1_replay.get("/api/me").status_code == 401

    # Client2 still works until logout-all
    assert client2.get("/api/me").status_code == 200
    c2_access = client2.cookies.get(security.ACCESS_COOKIE)
    assert client2.post("/api/auth/logout-all").status_code == 200

    c2_replay = make_client()
    c2_replay.cookies.set(security.ACCESS_COOKIE, c2_access)
    assert c2_replay.get("/api/me").status_code == 401


def test_cookie_secure_flag_enabled_in_https_profile(monkeypatch, make_client) -> None:
    monkeypatch.setenv("COOKIE_SECURE", "true")
    client = make_client()
    resp = _register(client)
    assert resp.status_code == 201
    set_cookies = resp.headers.get_list("set-cookie")
    assert set_cookies
    for hdr in set_cookies:
        assert "HttpOnly" in hdr
        assert "Secure" in hdr
        assert "max-age" not in hdr.lower()
        assert "expires=" not in hdr.lower()


def test_refresh_rotation_preserves_absolute_expiry(make_client, db_engine, fake_clock) -> None:
    fake_clock.advance(-120)
    client = make_client()
    assert _register(client).status_code == 201
    fake_clock.advance(60)
    response = client.post("/api/auth/refresh")
    assert response.status_code == 200
    assert all("max-age" not in hdr.lower() for hdr in response.headers.get_list("set-cookie"))

    with make_session_factory(db_engine)() as db:
        records = db.scalars(select(RefreshToken)).all()
    assert len(records) == 2
    assert len({ensure_utc(record.expires_at) for record in records}) == 1
