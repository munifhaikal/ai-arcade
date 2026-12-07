"""Persistent per-user Player build settings, runtime secrets, and key validation."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Any

import httpx

from shared.arcade import llm_settings, model_base_url

_ENV_SETTING_KEYS = {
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


def player_mode_enabled() -> bool:
    """Return True when running in bundled/local single-player Player mode."""
    return os.environ.get("PLAYER_MODE", "").strip().lower() in {"1", "true", "yes", "on"}


def get_data_dir() -> Path:
    """Resolve and create the persistent per-user data directory for Player builds."""
    override = os.environ.get("ARCADE_DATA_DIR", "").strip()
    if override:
        base = Path(override)
    elif os.name == "nt":
        appdata = os.environ.get("APPDATA", "").strip() or str(Path.home() / "AppData" / "Roaming")
        base = Path(appdata) / "AIArcade"
    else:
        xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
        base = Path(xdg) / "ai-arcade"
    base.mkdir(parents=True, exist_ok=True)
    return base


def settings_path(data_dir: Path | None = None) -> Path:
    """Return the path to player_settings.json (honoring ARCADE_SETTINGS_PATH override)."""
    override = os.environ.get("ARCADE_SETTINGS_PATH", "").strip()
    if override and data_dir is None:
        return Path(override)
    resolved_dir = data_dir or get_data_dir()
    return resolved_dir / "player_settings.json"


def ensure_runtime_secrets(data_dir: Path | None = None) -> dict[str, str]:
    """Load or generate per-user random JWT and internal secrets (never shipped)."""
    resolved_dir = data_dir or get_data_dir()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    secrets_file = resolved_dir / "runtime_secrets.json"
    if secrets_file.exists():
        try:
            data = json.loads(secrets_file.read_text(encoding="utf-8"))
            if data.get("JWT_SECRET") and data.get("INTERNAL_SECRET"):
                return {
                    "JWT_SECRET": str(data["JWT_SECRET"]),
                    "INTERNAL_SECRET": str(data["INTERNAL_SECRET"]),
                }
        except (OSError, ValueError):
            pass

    generated = {
        "JWT_SECRET": secrets.token_hex(48),
        "INTERNAL_SECRET": secrets.token_hex(32),
    }
    secrets_file.write_text(json.dumps(generated, indent=2), encoding="utf-8")
    if os.name != "nt":
        try:
            os.chmod(secrets_file, 0o600)
        except OSError:
            pass
    return generated


def load_settings(path: Path | None = None) -> dict[str, str]:
    """Read player_settings.json safely, returning empty dict if not created yet."""
    target = path or settings_path()
    if not target.exists():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items() if v is not None}


def save_settings(values: dict[str, Any], path: Path | None = None) -> dict[str, str]:
    """Persist validated Player settings only to the user's local settings folder."""
    target = path or settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)

    current = load_settings(target)
    provider = str(values.get("provider", values.get("LLM_PROVIDER", current.get("LLM_PROVIDER", "")))).strip().lower()
    model = str(values.get("model", values.get("LLM_MODEL", current.get("LLM_MODEL", "")))).strip()
    base_url = str(values.get("base_url", values.get("LLM_BASE_URL", current.get("LLM_BASE_URL", "")))).strip()

    raw_api_key = values.get("api_key", values.get("LLM_API_KEY"))
    if raw_api_key is not None and str(raw_api_key).strip():
        api_key = str(raw_api_key).strip()
    elif provider == "fake":
        api_key = ""
    else:
        api_key = current.get("LLM_API_KEY", "")

    smtp_host = str(values.get("smtp_host", values.get("SMTP_HOST", current.get("SMTP_HOST", "")))).strip()
    smtp_port = str(values.get("smtp_port", values.get("SMTP_PORT", current.get("SMTP_PORT", "587")))).strip() or "587"
    smtp_user = str(values.get("smtp_user", values.get("SMTP_USER", current.get("SMTP_USER", "")))).strip()
    raw_smtp_pass = values.get("smtp_pass", values.get("SMTP_PASS"))
    if raw_smtp_pass is not None and str(raw_smtp_pass).strip():
        smtp_pass = str(raw_smtp_pass).strip()
    elif not smtp_host:
        smtp_pass = ""
    else:
        smtp_pass = current.get("SMTP_PASS", "")
    smtp_from = str(values.get("smtp_from", values.get("SMTP_FROM", current.get("SMTP_FROM", "")))).strip() or smtp_user

    enable_reset = bool(smtp_host and smtp_from and smtp_user and smtp_pass)
    if provider == "fake" and not model:
        model = "fake"

    payload: dict[str, str] = {
        "LLM_PROVIDER": provider or "fake",
        "LLM_MODEL": model or ("fake" if provider == "fake" else ""),
        "LLM_API_KEY": api_key,
        "LLM_BASE_URL": base_url,
        "SMTP_HOST": smtp_host,
        "SMTP_PORT": smtp_port,
        "SMTP_USER": smtp_user,
        "SMTP_PASS": smtp_pass,
        "SMTP_FROM": smtp_from,
        "RESET_EMAIL_ENABLED": "true" if enable_reset else "false",
    }

    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(target)
    if os.name != "nt":
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass

    for key in _ENV_SETTING_KEYS:
        os.environ[key] = payload.get(key, "")

    return payload


def is_configured(path: Path | None = None) -> bool:
    """Return True when Player mode has usable LLM configuration saved."""
    if not player_mode_enabled():
        return True
    saved = load_settings(path)
    if not saved:
        return False
    provider = saved.get("LLM_PROVIDER", "").strip().lower()
    if provider == "fake":
        return True
    return bool(provider and saved.get("LLM_MODEL", "").strip() and saved.get("LLM_API_KEY", "").strip())


def public_status(path: Path | None = None) -> dict[str, Any]:
    """Return browser-safe setup status without ever exposing secrets."""
    pm = player_mode_enabled()
    if not pm:
        model = llm_settings()
        return {
            "player_mode": False,
            "configured": True,
            "provider": model["LLM_PROVIDER"],
            "model": model["LLM_MODEL"],
            "has_api_key": bool(model["LLM_API_KEY"]),
            "reset_email_enabled": os.environ.get("RESET_EMAIL_ENABLED", "true").lower() == "true",
            "smtp_host": "",
            "smtp_port": "",
            "smtp_from": "",
            "data_dir": "",
        }

    saved = load_settings(path)
    provider = saved.get("LLM_PROVIDER", "") or os.environ.get("LLM_PROVIDER", "")
    model = saved.get("LLM_MODEL", "") or os.environ.get("LLM_MODEL", "")
    has_key = bool(saved.get("LLM_API_KEY", "").strip())
    smtp_enabled = saved.get("RESET_EMAIL_ENABLED", "false").lower() == "true"
    return {
        "player_mode": True,
        "configured": is_configured(path),
        "provider": provider,
        "model": model,
        "base_url": saved.get("LLM_BASE_URL", ""),
        "has_api_key": has_key,
        "reset_email_enabled": smtp_enabled,
        "smtp_host": saved.get("SMTP_HOST", ""),
        "smtp_port": saved.get("SMTP_PORT", "587"),
        "smtp_from": saved.get("SMTP_FROM", ""),
        "data_dir": str(get_data_dir()),
    }


def test_llm_key(
    provider: str,
    model: str,
    api_key: str,
    base_url: str = "",
) -> tuple[bool, str]:
    """Validate and lightly probe an LLM API key without exposing credentials."""
    prov = (provider or "").strip().lower()
    mod = (model or "").strip()
    key = (api_key or "").strip()
    burl = (base_url or "").strip().rstrip("/")

    if prov == "fake":
        return True, "Practice mode selected (offline deterministic replies, no API key needed)."
    if not prov:
        return False, "Please select a model provider."
    if not mod or mod.lower() == "fake":
        return False, "Please enter a model name (for example gpt-4o-mini or gemini-2.5-flash)."
    if not key:
        return False, "Please enter an API key."

    try:
        root = model_base_url(prov, burl)
        resp = httpx.get(f"{root}/models", headers={"Authorization": f"Bearer {key}"}, timeout=10.0)
    except ValueError as exc:
        return False, str(exc)
    except httpx.TimeoutException:
        return False, "Timed out reaching the model provider. Check your internet connection."
    except httpx.RequestError:
        return False, "Could not reach the AI provider. Check your connection and the provider address."

    if resp.status_code == 200:
        return True, f"Key verified for {prov} ({mod})."
    if resp.status_code in (401, 403):
        return False, "The AI provider rejected this API key. Check the key and try again."
    if resp.status_code == 429:
        return False, "The AI provider is limiting requests. Wait a moment before testing the key again."
    if resp.status_code >= 500:
        return False, "The AI provider is having trouble. Try testing the key again in a moment."
    return False, "The AI provider couldn’t verify the key. Check the provider address and settings."
