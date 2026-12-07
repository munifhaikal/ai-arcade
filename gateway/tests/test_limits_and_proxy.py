"""Server-side rate limiting, daily model budget, and protected proxy tests."""

from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from gateway import config
from gateway.tests.conftest import TEST_INTERNAL_SECRET
from shared.arcade import PROVIDER_HEADER, gateway_model_scope, llm_settings


def _register(client, email="limit@example.com", username="LimitPlayer", password="ValidLimitPassword!1"):
    return client.post(
        "/api/auth/register",
        json={
            "email": email,
            "username": username,
            "password": password,
            "password_again": password,
        },
    )


def test_model_provider_is_saved_per_account_and_forwarded(make_client, monkeypatch) -> None:
    monkeypatch.delenv("PLAYER_MODE", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("OPENAI_MODEL", "openai-example")
    monkeypatch.setenv("OPENAI_API_KEY", "openai-test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-example")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")

    def model_response(request: httpx.Request) -> httpx.Response:
        with gateway_model_scope(request.headers):
            model = llm_settings()["LLM_MODEL"]
        if request.headers.get("accept") == "text/event-stream":
            return httpx.Response(200, text=f"data: {model}\n\n", headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"model": model})

    transport = httpx.MockTransport(model_response)
    player = make_client(proxy_transport=transport)
    other = make_client(proxy_transport=transport)
    endpoint = "/api/account/model-provider"
    assert player.get(endpoint).status_code == 401
    assert _register(player).status_code == 201
    assert _register(other, email="other@example.com", username="OtherPlayer").status_code == 201

    saved = player.patch(endpoint, json={"provider": "google"})
    assert saved.status_code == 200
    assert saved.json()["provider"] == "google"
    assert "test-key" not in saved.text
    assert player.get(endpoint).json()["provider"] == "google"
    assert other.get(endpoint).json()["provider"] == "default"

    for route in ("mystery/games", "kitchen/orders", "quiz/games"):
        assert player.post(f"/api/games/{route}", json={}).json() == {"model": "gemini-example"}
    streamed = player.post(
        "/api/games/mystery/games/game-001/ask", headers={"accept": "text/event-stream"}, json={}
    )
    assert streamed.text == "data: gemini-example\n\n"
    assert other.post("/api/games/quiz/games", headers={PROVIDER_HEADER: "google"}, json={}).json() == {"model": "fake"}
    assert llm_settings()["LLM_MODEL"] == "fake"

    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.delenv("GEMINI_API_KEY_CONFIGURED", raising=False)
    assert player.patch(endpoint, json={"provider": "google"}).status_code == 400
    assert player.patch(endpoint, json={"provider": "openai"}).status_code == 200
    assert player.post("/api/games/quiz/games", json={}).json() == {"model": "openai-example"}
    assert player.patch(endpoint, json={"provider": "default"}).json()["provider"] == "default"


def test_login_rate_limit_sixth_attempt_429_and_recovers_after_window(make_client, fake_clock) -> None:
    client = make_client()
    assert _register(client).status_code == 201

    # 5 failed logins return 401
    for _ in range(5):
        r = client.post(
            "/api/auth/login",
            json={"email": "limit@example.com", "password": "wrong-password-123"},
        )
        assert r.status_code == 401

    # 6th attempt returns 429 with Retry-After
    r6 = client.post(
        "/api/auth/login",
        json={"email": "limit@example.com", "password": "wrong-password-123"},
    )
    assert r6.status_code == 429
    assert int(r6.headers["Retry-After"]) >= 1

    # After waiting past the 15-minute window, sign-in succeeds again
    fake_clock.advance(901)
    r_ok = client.post(
        "/api/auth/login",
        json={"email": "limit@example.com", "password": "ValidLimitPassword!1"},
    )
    assert r_ok.status_code == 200


def test_register_forgot_action_and_new_game_rate_limits(make_client, fake_clock) -> None:
    client = make_client()

    # Register limit (10/hour per IP)
    for i in range(10):
        r = _register(client, email=f"u{i}@example.com", username=f"User_{i}")
        assert r.status_code == 201
    r_reg_limit = _register(client, email="u10@example.com", username="User_10")
    assert r_reg_limit.status_code == 429
    assert "Retry-After" in r_reg_limit.headers

    # Forgot-password limit (3/hour per IP + email)
    for _ in range(3):
        assert client.post("/api/auth/forgot", json={"email": "u0@example.com"}).status_code == 200
    r_forgot_limit = client.post("/api/auth/forgot", json={"email": "u0@example.com"})
    assert r_forgot_limit.status_code == 429

    # New-game limit (10/hour per player)
    for _ in range(config.LIMITS["new_game"][0]):
        assert client.post("/api/games/mystery/games", json={}).status_code == 200
    assert client.post("/api/games/mystery/games", json={}).status_code == 429

    # Action limit (30/minute per player)
    for _ in range(config.LIMITS["action"][0]):
        assert (
            client.post("/api/games/mystery/games/game-001/ask", json={"question": "Alibi?"}).status_code
            == 200
        )
    r_action_limit = client.post(
        "/api/games/mystery/games/game-001/ask",
        json={"question": "One too many"},
    )
    assert r_action_limit.status_code == 429
    assert int(r_action_limit.headers["Retry-After"]) >= 1

    fake_clock.advance(61)
    assert (
        client.post("/api/games/mystery/games/game-001/ask", json={"question": "Recovered"}).status_code
        == 200
    )


def test_trusted_vs_untrusted_x_forwarded_for(make_client) -> None:
    client = make_client()
    # Direct testclient peer is 'testclient' (not in TRUSTED_PROXIES), so forged XFF is ignored
    # and all 10 registrations hit the same peer bucket.
    for i in range(10):
        r = client.post(
            "/api/auth/register",
            headers={"X-Forwarded-For": f"203.0.113.{i + 1}"},
            json={
                "email": f"xff{i}@example.com",
                "username": f"XffUser_{i}",
                "password": "ValidLimitPassword!1",
                "password_again": "ValidLimitPassword!1",
            },
        )
        assert r.status_code == 201
    r_blocked = client.post(
        "/api/auth/register",
        headers={"X-Forwarded-For": "203.0.113.99"},
        json={
            "email": "xff10@example.com",
            "username": "XffUser_10",
            "password": "ValidLimitPassword!1",
            "password_again": "ValidLimitPassword!1",
        },
    )
    assert r_blocked.status_code == 429


def test_daily_token_budget_reserve_settle_isolation_and_reset(monkeypatch, make_client, fake_clock) -> None:
    monkeypatch.setenv("DAILY_MODEL_TOKENS", "1000")
    client = make_client()
    internal = {"x-internal-secret": TEST_INTERNAL_SECRET}

    def reserve(player, tokens):
        return client.post("/internal/budget/reserve", headers=internal, json={"player_id": player, "tokens": tokens})

    # Only internal services may reserve or settle.
    assert client.post("/internal/budget/reserve", json={"player_id": "42", "tokens": 1}).status_code == 403
    assert client.post(
        "/internal/budget/reserve", headers={"x-internal-secret": "wrong"}, json={"player_id": "42", "tokens": 1}
    ).status_code == 403
    assert client.post(
        "/internal/budget/settle", json={"player_id": "42", "reservation_id": "x", "actual_tokens": 0}
    ).status_code == 403

    r1 = reserve("42", 700)
    assert r1.status_code == 200
    assert r1.json()["remaining"] == 300

    # A hold that does not fit is refused with 429, Retry-After up to the next UTC midnight, and a reason.
    r2 = reserve("42", 400)
    assert r2.status_code == 429
    wait = int(r2.headers["Retry-After"])
    assert 1 <= wait <= 86400
    assert "today's AI budget" in r2.json()["error"]["message"]

    # Settling with the provider-reported usage releases the unused part of the hold.
    settled = client.post(
        "/internal/budget/settle",
        headers=internal,
        json={"player_id": "42", "reservation_id": r1.json()["reservation_id"], "actual_tokens": 250},
    )
    assert settled.status_code == 200
    assert settled.json()["used"] == 250
    # A repeated settle is a no-op, so a retry cannot refund twice.
    again = client.post(
        "/internal/budget/settle",
        headers=internal,
        json={"player_id": "42", "reservation_id": r1.json()["reservation_id"], "actual_tokens": 0},
    )
    assert again.json() == {"settled": False, "used": 250, "limit": 1000, "remaining": 750}
    assert reserve("42", 400).status_code == 200

    # Each player has an independent budget.
    assert reserve("43", 1000).status_code == 200
    assert reserve("43", 1).status_code == 429
    assert reserve("42", 350).status_code == 200

    # The budget resets at the next UTC day.
    fake_clock.advance(86401)
    assert reserve("43", 1000).status_code == 200


def test_daily_token_budget_parallel_reservations_never_overspend(monkeypatch, rate_limiter) -> None:
    """Twenty concurrent holds of 100 against a 1,000 budget: exactly ten succeed (Memory and Redis)."""
    from concurrent.futures import ThreadPoolExecutor

    from fastapi import HTTPException

    from gateway import limits

    monkeypatch.setenv("DAILY_MODEL_TOKENS", "1000")

    def attempt(_):
        try:
            limits.reserve_model_tokens("77", 100, limiter=rate_limiter)
            return True
        except HTTPException as exc:
            assert exc.status_code == 429
            return False

    with ThreadPoolExecutor(max_workers=20) as pool:
        outcomes = list(pool.map(attempt, range(20)))
    assert outcomes.count(True) == 10
    assert limits.model_token_usage("77", limiter=rate_limiter)["used"] == 1000


def test_account_budget_route_shows_own_usage(make_client) -> None:
    client = make_client()
    assert client.get("/api/account/budget").status_code == 401
    assert _register(client).status_code == 201
    body = client.get("/api/account/budget").json()
    assert body["used"] == 0
    assert body["limit"] == 200000
    assert 1 <= body["resets_in_seconds"] <= 86400


def test_proxy_auth_allowlist_internal_secret_and_timeout(make_client, stub_game_app) -> None:
    # Direct call to game service without internal secret returns 403
    direct_stub = TestClient(stub_game_app)
    assert direct_stub.post("/games").status_code == 403

    # Signed-out call to gateway game route returns 401
    client = make_client()
    assert client.post("/api/games/mystery/games", json={}).status_code == 401

    assert _register(client).status_code == 201

    # Disallowed route returns 404
    assert client.post("/api/games/mystery/admin/secret", json={}).status_code == 404
    assert client.get("/api/games/mystery/games").status_code == 404

    # Allowed route forwards internal secret, player ID, Game ID, and X-Request-ID
    r_game = client.post(
        "/api/games/mystery/games",
        headers={"X-Request-ID": "req_proxy_test_1"},
        json={},
    )
    assert r_game.status_code == 200
    data = r_game.json()
    assert data["player_id"] == "1"
    assert data["player_game_id"].startswith("AA-")
    assert data["request_id"] == "req_proxy_test_1"
    assert r_game.headers["X-Request-ID"] == "req_proxy_test_1"

    # Simulated upstream timeout returns safe 504 error envelope (no stack trace)
    async def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("upstream timed out")

    timeout_client = make_client(proxy_transport=httpx.MockTransport(timeout_handler))
    assert (
        timeout_client.post(
            "/api/auth/login",
            json={"email": "limit@example.com", "password": "ValidLimitPassword!1"},
        ).status_code
        == 200
    )
    r_timeout = timeout_client.post("/api/games/mystery/games", json={})
    assert r_timeout.status_code == 504
    err_body = r_timeout.json()
    assert err_body["error"]["code"] == "gateway_timeout"
    assert "traceback" not in str(err_body).lower()
