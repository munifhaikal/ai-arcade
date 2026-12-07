"""Fixtures for dual-DB (SQLite + PostgreSQL) and dual-limiter (Memory + Redis) gateway tests."""

from __future__ import annotations

import os
import sys
import time
import uuid
from pathlib import Path
from typing import Callable

import httpx
import pytest
from fastapi import Depends, FastAPI, Header
from fastapi.testclient import TestClient
from sqlalchemy import text

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from gateway import limits
from gateway.db import Base, create_db_engine, init_db
from gateway.main import create_app
from shared.arcade import from_gateway

TEST_JWT_SECRET = "test-jwt-secret-at-least-32-bytes-long-0123456789"
TEST_INTERNAL_SECRET = "test-internal-secret-value-abcdef"


class FakeClock:
    """Deterministic controllable clock for token expiry and rate-limit tests."""

    def __init__(self, start: float | None = None) -> None:
        self._now = float(int(time.time()) if start is None else start)

    def now(self) -> float:
        return self._now

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> float:
        self._now += seconds
        return self._now


@pytest.fixture(autouse=True)
def _base_test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("INTERNAL_SECRET", TEST_INTERNAL_SECRET)
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("RESET_EMAIL_ENABLED", "true")
    monkeypatch.setenv("SITE_URL", "http://localhost:3100")
    monkeypatch.setenv("ALLOWED_ORIGIN", "http://localhost:3100")
    monkeypatch.setenv("TRUSTED_PROXIES", "10.0.0.10")
    monkeypatch.setenv("DAILY_MODEL_TOKENS", "200000")


def _db_backends() -> list[str]:
    backends = ["sqlite"]
    if os.environ.get("TEST_POSTGRES_URL", "").strip():
        backends.append("postgres")
    return backends


def _limiter_backends() -> list[str]:
    backends = ["memory"]
    if os.environ.get("TEST_REDIS_URL", "").strip():
        backends.append("redis")
    return backends


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


@pytest.fixture(params=_db_backends())
def db_engine(request: pytest.FixtureRequest, tmp_path: Path):
    backend = request.param
    if backend == "sqlite":
        db_file = tmp_path / "gateway_test.sqlite3"
        engine = create_db_engine(f"sqlite:///{db_file}")
        init_db(engine)
        try:
            yield engine
        finally:
            engine.dispose()
        return

    pg_url = os.environ["TEST_POSTGRES_URL"].strip()
    engine = create_db_engine(pg_url)
    init_db(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE results, revoked_tokens, refresh_tokens, reset_tokens, users "
                "RESTART IDENTITY CASCADE"
            )
        )
    try:
        yield engine
    finally:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "TRUNCATE TABLE results, revoked_tokens, refresh_tokens, reset_tokens, users "
                    "RESTART IDENTITY CASCADE"
                )
            )
        engine.dispose()


@pytest.fixture(params=_limiter_backends())
def rate_limiter(request: pytest.FixtureRequest, fake_clock: FakeClock):
    backend = request.param
    if backend == "memory":
        yield limits.MemoryRateLimiter(clock=fake_clock)
        return

    redis_url = os.environ["TEST_REDIS_URL"].strip()
    prefix = f"test:{uuid.uuid4().hex}:"
    limiter = limits.RedisRateLimiter(redis_url, clock=fake_clock, prefix=prefix)
    try:
        yield limiter
    finally:
        keys = limiter.client.keys(f"{prefix}*")
        if keys:
            limiter.client.delete(*keys)
        limiter.client.close()


def build_stub_game_app() -> FastAPI:
    """Create a stub upstream game service protected by shared.arcade.from_gateway."""
    stub = FastAPI()

    @stub.post("/games")
    def create_game(
        player_id: str = Depends(from_gateway),
        x_request_id: str = Header(default=""),
        x_player_game_id: str = Header(default=""),
    ):
        return {
            "id": "game-001",
            "player_id": player_id,
            "player_game_id": x_player_game_id,
            "request_id": x_request_id,
        }

    @stub.post("/games/{game_id}/ask")
    def ask_game(
        game_id: str,
        payload: dict,
        player_id: str = Depends(from_gateway),
        x_request_id: str = Header(default=""),
    ):
        return {
            "game_id": game_id,
            "player_id": player_id,
            "question": payload.get("question"),
            "request_id": x_request_id,
        }

    @stub.post("/games/{game_id}/slow")
    async def slow_game(game_id: str, player_id: str = Depends(from_gateway)):
        raise httpx.ReadTimeout("simulated timeout")

    return stub


@pytest.fixture
def sent_mails() -> list[tuple[str, str]]:
    return []


@pytest.fixture
def stub_game_app() -> FastAPI:
    return build_stub_game_app()


@pytest.fixture
def make_client(
    db_engine,
    rate_limiter,
    fake_clock: FakeClock,
    sent_mails: list[tuple[str, str]],
    stub_game_app: FastAPI,
) -> Callable[..., TestClient]:
    def _factory(
        *,
        proxy_transport: httpx.AsyncBaseTransport | None = None,
        send_mail: Callable[[str, str], None] | None = None,
    ) -> TestClient:
        mail_fn = send_mail or (lambda email, code: sent_mails.append((email, code)))
        transport = proxy_transport or httpx.ASGITransport(app=stub_game_app)
        app = create_app(
            engine=db_engine,
            limiter=rate_limiter,
            send_mail=mail_fn,
            clock=fake_clock,
            proxy_transport=transport,
        )
        return TestClient(app)

    return _factory
