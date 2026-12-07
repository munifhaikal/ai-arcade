"""Shared environment settings, model mode validation, and gateway auth helpers."""

import hmac
import json
import os
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from urllib.parse import urlsplit
from dotenv import load_dotenv

load_dotenv(override=False)

DEFAULTS = {
    "LLM_PROVIDER": "fake",
    "LLM_MODEL": "fake",
    "LLM_API_KEY": "",
    "LLM_BASE_URL": "",
}
_MODEL_PROFILES = {
    "openai": ("OPENAI_MODEL", "OPENAI_API_KEY"),
    "google": ("GEMINI_MODEL", "GEMINI_API_KEY"),
    "gemini": ("GEMINI_MODEL", "GEMINI_API_KEY"),
}
SELECTABLE_PROVIDERS = {"openai": "OpenAI", "google": "Google Gemini"}
PROVIDER_HEADER = "x-arcade-model-provider"
_request_provider: ContextVar[str] = ContextVar("arcade_request_provider", default="")


def configured_provider_models() -> dict[str, str]:
    """Return only the selectable profiles that have a model and key configured."""
    if os.environ.get("PLAYER_MODE", "").strip().lower() in {"1", "true", "yes", "on"}:
        return {}
    models = {}
    for provider in SELECTABLE_PROVIDERS:
        model_name, key_name = _MODEL_PROFILES[provider]
        model = setting(model_name, "")
        if model and model.lower() != "fake" and (
            setting(key_name, "") or setting(f"{key_name}_CONFIGURED", "") == "true"
        ):
            models[provider] = model
    return models


def _uses_model_profiles() -> bool:
    if os.environ.get("PLAYER_MODE", "").strip().lower() in {"1", "true", "yes", "on"}:
        return False
    return any(os.environ.get(name, "").strip() for fields in _MODEL_PROFILES.values() for name in fields)

_DYNAMIC_SETTINGS_KEYS = {
    "LLM_PROVIDER",
    "LLM_MODEL",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASS",
    "SMTP_FROM",
    "RESET_EMAIL_ENABLED",
}


def _player_setting_override(name: str) -> str:
    if name not in _DYNAMIC_SETTINGS_KEYS:
        return ""
    if os.environ.get("PLAYER_MODE", "").strip().lower() not in {"1", "true", "yes", "on"}:
        return ""
    settings_file = os.environ.get("ARCADE_SETTINGS_PATH", "").strip()
    if not settings_file:
        return ""
    path = Path(settings_file)
    if not path.exists():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return str(data.get(name, "")).strip()
    except (OSError, ValueError):
        return ""
    return ""


def setting(name: str, default: str | None = None) -> str:
    """Read a trimmed setting from Player settings (if active), env, or default."""
    dyn = _player_setting_override(name)
    if dyn:
        return dyn
    value = os.environ.get(name, "").strip()
    if value:
        return value
    if name in _DYNAMIC_SETTINGS_KEYS and os.environ.get("PLAYER_MODE", "").strip().lower() in {"1", "true", "yes", "on"}:
        settings_file = os.environ.get("ARCADE_SETTINGS_PATH", "").strip()
        if settings_file and Path(settings_file).exists():
            # Explicit empty string in player_settings.json (e.g. cleared API key in fake mode)
            return "" if default is None else default
    if default is None:
        raise RuntimeError(f"{name} is not set. Add it to .env")
    return default


def llm_settings() -> dict[str, str]:
    """Return the shared LLM configuration dictionary."""
    cfg = {name: setting(name, default) for name, default in DEFAULTS.items()}
    override = _request_provider.get()
    provider = override or cfg["LLM_PROVIDER"].lower()
    if override:
        cfg["LLM_PROVIDER"] = provider
    if provider == "fake":
        cfg.update(LLM_MODEL="fake", LLM_API_KEY="", LLM_BASE_URL="")
        return cfg

    fields = _MODEL_PROFILES.get(provider)
    if fields and _uses_model_profiles():
        model_name, key_name = fields
        cfg.update(
            LLM_MODEL=setting(model_name, ""),
            LLM_API_KEY=setting(key_name, ""),
            LLM_BASE_URL="",
        )
    return cfg


def is_fake() -> bool:
    """Return True when the configured LLM provider is the deterministic practice model."""
    return llm_settings()["LLM_PROVIDER"].strip().lower() == "fake"


def validate_llm_settings(cfg: dict[str, str] | None = None) -> dict[str, str]:
    """Validate LLM settings, enforcing required credentials in real-provider mode."""
    resolved = dict(cfg) if cfg is not None else llm_settings()
    provider = resolved.get("LLM_PROVIDER", "").strip().lower()
    if not provider:
        raise RuntimeError("LLM_PROVIDER is not set. Add it to .env")
    if provider == "fake":
        return resolved

    model_field, key_field = (
        _MODEL_PROFILES.get(provider, ("LLM_MODEL", "LLM_API_KEY"))
        if cfg is None and _uses_model_profiles()
        else ("LLM_MODEL", "LLM_API_KEY")
    )
    missing: list[str] = []
    model = resolved.get("LLM_MODEL", "").strip()
    if not model or model.lower() == "fake":
        missing.append(model_field)
    if not resolved.get("LLM_API_KEY", "").strip():
        missing.append(key_field)

    if missing:
        joined = ", ".join(missing)
        raise RuntimeError(
            f"Missing required real-mode LLM setting(s) for provider '{provider}': {joined}. Add them to .env"
        )
    return resolved


def model_base_url(provider: str, custom_url: str = "") -> str:
    """Resolve the OpenAI-compatible transport used by every game framework."""
    provider = provider.strip().lower()
    default_urls = {
        "openai": "https://api.openai.com/v1",
        "google": "https://generativelanguage.googleapis.com/v1beta/openai",
        "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    }
    endpoint = custom_url.strip().rstrip("/") or default_urls.get(provider, "")
    if not endpoint:
        raise ValueError("Enter a base URL for your OpenAI-compatible provider.")
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme not in ("http", "https") or not parsed.hostname
        or parsed.username or parsed.password or parsed.query or parsed.fragment
    ):
        raise ValueError("Enter a valid provider base URL without credentials or query parameters.")
    return endpoint


def new_request_id() -> str:
    """Generate a correlation request ID shared across gateway and game services."""
    return "req_" + uuid.uuid4().hex[:12]


def verify_gateway_headers(x_internal_secret: str, x_player_id: str) -> str:
    """Validate internal gateway credentials and return the verified player ID."""
    expected = setting("INTERNAL_SECRET")
    if not x_internal_secret or not hmac.compare_digest(x_internal_secret, expected) or not x_player_id.strip():
        raise PermissionError("Only the gateway may call this.")
    return x_player_id.strip()


@contextmanager
def gateway_model_scope(headers: Mapping[str, str]) -> Iterator[None]:
    """Apply a gateway-selected profile for the lifetime of the game request."""
    provider = headers.get(PROVIDER_HEADER, "")
    if provider in SELECTABLE_PROVIDERS:
        try:
            verify_gateway_headers(headers.get("x-internal-secret", ""), headers.get("x-player-id", ""))
        except (PermissionError, RuntimeError):
            provider = ""
    else:
        provider = ""
    token = _request_provider.set(provider)
    try:
        yield
    finally:
        _request_provider.reset(token)


try:
    from fastapi import Header, HTTPException
except ImportError:  # pragma: no cover - optional in non-FastAPI service venvs
    pass
else:

    def from_gateway(
        x_internal_secret: str = Header(default=""),
        x_player_id: str = Header(default=""),
    ) -> str:
        """FastAPI dependency enforcing internal gateway secret and player ID headers."""
        try:
            return verify_gateway_headers(x_internal_secret, x_player_id)
        except (PermissionError, RuntimeError) as exc:
            raise HTTPException(status_code=403, detail="Only the gateway may call this.") from exc
