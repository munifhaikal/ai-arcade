"""Gateway configuration dials and dynamic environment accessors."""

from __future__ import annotations

import os

from shared.arcade import setting

MIN_PASSWORD = 10
MAX_PASSWORD = 256
USERNAME_PATTERN = r"[A-Za-z0-9_]{3,20}"
RESERVED_NAMES = {
    "admin",
    "root",
    "moderator",
    "support",
    "system",
    "staff",
    "arcade",
    "api",
    "null",
    "undefined",
}
COMMON_PASSWORDS = {
    "password123",
    "password1234",
    "1234567890",
    "123456789012",
    "qwertyuiop",
    "letmein123",
    "welcome123",
    "iloveyou123",
    "admin12345",
    "football123",
}
RESET_MINUTES = 30
ACCESS_MINUTES = 15
REFRESH_DAYS = 7
JWT_ALGORITHM = "HS256"
SITE_URL = os.environ.get("SITE_URL", "http://localhost:3100").strip() or "http://localhost:3100"

LIMITS: dict[str, tuple[int, int]] = {
    "login": (5, 900),
    "register": (10, 3600),
    "forgot": (3, 3600),
    "forgot_ip": (10, 3600),
    "action": (30, 60),
    "poll": (180, 60),
    "new_game": (10, 3600),
    "leaderboard": (60, 60),
}
# Spending limit: model tokens (input + output, as reported by the provider) per player per UTC day.
# 200,000 tokens is about 19 measured Quiz games or 38 Kitchen orders (reports/summary.json).
DAILY_MODEL_TOKENS = 200_000


def site_url() -> str:
    """Return the configured public site URL without trailing slash."""
    return setting("SITE_URL", SITE_URL).rstrip("/")


def jwt_secret() -> str:
    """Return the HS256 JWT signing secret, enforcing at least 32 characters/bytes."""
    secret = setting("JWT_SECRET")
    if len(secret.encode("utf-8")) < 32:
        raise RuntimeError("JWT_SECRET must be at least 32 bytes.")
    return secret


def internal_secret() -> str:
    """Return the shared internal secret for gateway-to-game-service calls."""
    return setting("INTERNAL_SECRET")


def cookie_secure() -> bool:
    """Return True when auth cookies must carry the Secure flag."""
    return setting("COOKIE_SECURE", "false").strip().lower() in {"1", "true", "yes", "on"}


def allowed_origins() -> list[str]:
    """Return allowed browser origins configured via ALLOWED_ORIGIN."""
    raw = setting("ALLOWED_ORIGIN", site_url())
    return [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]


def trusted_proxies() -> set[str]:
    """Return the set of trusted proxy client IPs allowed to set X-Forwarded-For."""
    raw = setting("TRUSTED_PROXIES", "")
    return {item.strip() for item in raw.split(",") if item.strip()}


def reset_email_enabled() -> bool:
    """Return True when forgot-password email delivery is enabled."""
    return setting("RESET_EMAIL_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}


def daily_model_tokens() -> int:
    """Return the per-player daily model-token budget (DAILY_MODEL_TOKENS in .env overrides)."""
    raw = setting("DAILY_MODEL_TOKENS", str(DAILY_MODEL_TOKENS))
    return max(1, int(raw))
