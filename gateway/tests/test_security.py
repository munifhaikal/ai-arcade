"""Phase 7 security tests for response secret scanning, cookie flags, and log redaction."""

from __future__ import annotations

import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from gateway import config
from gateway.main import create_app


FORBIDDEN_LEAK_STRINGS = [
    "$argon2",
    "Traceback (most recent call last)",
    "test-jwt-secret-at-least-32-bytes-long-0123456789",
    "test-internal-secret-value-abcdef",
    "sk-test-never-leak-key",
    "INTERNAL_SECRET",
    "JWT_SECRET",
]


def _assert_no_leaks(text: str, extra_forbidden: list[str] | None = None) -> None:
    targets = list(FORBIDDEN_LEAK_STRINGS) + list(extra_forbidden or [])
    for secret in targets:
        assert secret not in text, f"Unexpected secret leak in response/log: {secret}"


def test_response_scan_and_no_store_headers(
    make_client,
    sent_mails,
    monkeypatch,
) -> None:
    monkeypatch.setenv("LLM_API_KEY", "sk-test-never-leak-key")
    monkeypatch.setenv("ARCADE_SILENCE_LOGS", "0")

    client = make_client()
    log_capture = io.StringIO()

    with redirect_stdout(log_capture):
        # Register Player A
        r_reg_a = client.post(
            "/api/auth/register",
            json={
                "email": "alice@example.com",
                "username": "alice_one",
                "password": "StrongPassword!123",
                "password_again": "StrongPassword!123",
            },
        )
        assert r_reg_a.status_code == 201
        assert r_reg_a.headers.get("Cache-Control") == "no-store"
        assert r_reg_a.headers.get("X-Request-ID")

        # Register Player B in separate client
        client_b = make_client()
        r_reg_b = client_b.post(
            "/api/auth/register",
            json={
                "email": "bob_private@example.com",
                "username": "bob_two",
                "password": "AnotherPassword!456",
                "password_again": "AnotherPassword!456",
            },
        )
        assert r_reg_b.status_code == 201

        # Trigger various success, validation, 404, 401, forgot, and 429 responses
        responses = [
            r_reg_a,
            client.get("/api/me"),
            client.get("/api/leaderboard/mystery"),
            client.post("/api/games/mystery/games", json={}),
            client.post("/api/games/mystery/unknown_action", json={}),
            client.post("/api/auth/login", json={"email": "alice@example.com", "password": "wrong"}),
            client.post("/api/auth/forgot", json={"email": "alice@example.com"}),
            client.post("/api/auth/register", json={"bad": "shape"}),
        ]

        # Exhaust login limit to trigger 429
        for _ in range(5):
            responses.append(
                client.post("/api/auth/login", json={"email": "ratelimited@example.com", "password": "wrong"})
            )
        r_429 = client.post("/api/auth/login", json={"email": "ratelimited@example.com", "password": "wrong"})
        assert r_429.status_code == 429
        assert r_429.headers.get("Retry-After")
        responses.append(r_429)

        for resp in responses:
            _assert_no_leaks(
                resp.text,
                extra_forbidden=[
                    "bob_private@example.com",
                    "StrongPassword!123",
                    "AnotherPassword!456",
                ],
            )

        # Verify leaderboard never leaks either player's email
        for board_name in ("mystery", "kitchen", "quiz"):
            r_board = client.get(f"/api/leaderboard/{board_name}")
            assert r_board.status_code == 200
            _assert_no_leaks(
                r_board.text,
                extra_forbidden=["alice@example.com", "bob_private@example.com"],
            )

    # Scan structured JSON logs emitted to stdout: zero passwords/emails/tokens/keys
    log_text = log_capture.getvalue()
    _assert_no_leaks(
        log_text,
        extra_forbidden=[
            "alice@example.com",
            "bob_private@example.com",
            "StrongPassword!123",
            "AnotherPassword!456",
        ],
    )
    json_lines = [line for line in log_text.splitlines() if line.strip().startswith("{")]
    assert len(json_lines) >= 5
    for line in json_lines:
        row = json.loads(line)
        assert "time" in row and "service" in row and "level" in row and "event" in row


def test_unhandled_500_never_leaks_traceback(db_engine, rate_limiter, fake_clock) -> None:
    app = create_app(engine=db_engine, limiter=rate_limiter, clock=fake_clock)

    @app.get("/api/boom")
    def boom_route():
        raise RuntimeError("sensitive internal detail sk-test-never-leak-key")

    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get("/api/boom")
    assert resp.status_code == 500
    assert resp.headers.get("Cache-Control") == "no-store"
    assert resp.headers.get("X-Request-ID")
    _assert_no_leaks(resp.text)
    assert resp.json()["error"]["code"] == "internal_error"


def test_secure_cookie_flag_enabled_under_https_profile(make_client, monkeypatch) -> None:
    monkeypatch.setenv("COOKIE_SECURE", "true")
    client = make_client()
    resp = client.post(
        "/api/auth/register",
        json={
            "email": "https_user@example.com",
            "username": "https_player",
            "password": "StrongPassword!789",
            "password_again": "StrongPassword!789",
        },
    )
    assert resp.status_code == 201
    set_cookies = resp.headers.get_list("set-cookie")
    assert len(set_cookies) == 2
    for cookie_hdr in set_cookies:
        lower = cookie_hdr.lower()
        assert "httponly" in lower
        assert "samesite=lax" in lower
        assert "secure" in lower
