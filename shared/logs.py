"""Structured single-line JSON logging and secret redaction for AI Arcade."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from shared.arcade import new_request_id

SERVICE_NAME = os.environ.get("SERVICE_NAME", "arcade").strip() or "arcade"
MAX_FIELD_LENGTH = 200

NEVER_LOG: set[str] = {
    "password",
    "password_again",
    "current_password",
    "new_password",
    "password_hash",
    "token",
    "access_token",
    "refresh_token",
    "token_hash",
    "reset_code",
    "code",
    "api_key",
    "llm_api_key",
    "secret",
    "jwt_secret",
    "internal_secret",
    "authorization",
    "cookie",
    "set-cookie",
    "email",
    "killer",
    "answer_key",
    "correct",
    "prompt",
    "system_prompt",
    "user_prompt",
    "raw_input",
    "smtp_pass",
}

_ALLOWED_METRIC_KEYS = {
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "tokens_used",
    "max_tokens",
}

_SENSITIVE_SUBSTRINGS = (
    "password",
    "secret",
    "token",
    "api_key",
    "cookie",
    "authorization",
    "email",
    "prompt",
    "answer_key",
)

_LOG_LOCK = threading.Lock()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    if lowered in _ALLOWED_METRIC_KEYS:
        return False
    if lowered in NEVER_LOG:
        return True
    return any(part in lowered for part in _SENSITIVE_SUBSTRINGS)


def _clean_value(val: Any) -> Any:
    if val is None or isinstance(val, (bool, int, float)):
        return val
    if isinstance(val, dict):
        return clean_fields(val)
    if isinstance(val, (list, tuple)):
        return [_clean_value(item) for item in val[:20]]
    text = str(val)
    if len(text) > MAX_FIELD_LENGTH:
        return text[: MAX_FIELD_LENGTH - 3] + "..."
    return text


def clean_fields(fields: dict[str, Any] | None) -> dict[str, Any]:
    """Strip sensitive keys and truncate oversized values before emitting logs."""
    if not fields:
        return {}
    cleaned: dict[str, Any] = {}
    for key, val in fields.items():
        key_str = str(key)
        if _is_sensitive_key(key_str):
            continue
        cleaned[key_str] = _clean_value(val)
    return cleaned


def log_event(
    event: str,
    *,
    level: str = "INFO",
    service: str | None = None,
    request_id: str = "",
    player_id: str = "",
    game: str = "",
    game_id: str = "",
    step: str = "",
    outcome: str = "",
    stream=None,
    **fields: Any,
) -> dict[str, Any]:
    """Emit one single-line JSON log object with redaction and optional file sink."""
    resolved_service = (
        (service or "").strip()
        or os.environ.get("SERVICE_NAME", "").strip()
        or SERVICE_NAME
    )
    payload: dict[str, Any] = {
        "time": _utc_now_iso(),
        "service": resolved_service,
        "level": level.strip().upper() or "INFO",
        "event": event,
    }
    if request_id:
        payload["request_id"] = str(request_id)
    if player_id:
        payload["player_id"] = str(player_id)
    if game:
        payload["game"] = str(game)
    if game_id:
        payload["game_id"] = str(game_id)
    if step:
        payload["step"] = str(step)
    if outcome:
        payload["outcome"] = str(outcome)

    extra = clean_fields(fields)
    for key, val in extra.items():
        if key not in payload:
            payload[key] = val

    line = json.dumps(payload, ensure_ascii=False)
    target_stream = sys.stdout if stream is None else stream
    log_file = os.environ.get("LOG_FILE_PATH", "").strip()

    with _LOG_LOCK:
        target_stream.write(line + "\n")
        target_stream.flush()
        if log_file:
            path = Path(log_file)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    return payload


def timed_model_call(
    game: str,
    step: str,
    fn: Callable[[], Any],
    *,
    model: str = "",
    request_id: str = "",
    player_id: str = "",
    game_id: str = "",
    service: str | None = None,
    stream=None,
    **meta: Any,
) -> Any:
    """Execute a model call callable, measure latency_ms, and log outcome safely."""
    started = time.perf_counter()
    try:
        result = fn()
    except TimeoutError as exc:
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        log_event(
            "model_call",
            level="ERROR",
            service=service or game,
            request_id=request_id,
            player_id=player_id,
            game=game,
            game_id=game_id,
            step=step,
            outcome="timeout",
            stream=stream,
            model=model,
            latency_ms=latency_ms,
            error_type=type(exc).__name__,
            **meta,
        )
        raise
    except Exception as exc:
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        is_timeout = "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower()
        log_event(
            "model_call",
            level="ERROR",
            service=service or game,
            request_id=request_id,
            player_id=player_id,
            game=game,
            game_id=game_id,
            step=step,
            outcome="timeout" if is_timeout else "error",
            stream=stream,
            model=model,
            latency_ms=latency_ms,
            error_type=type(exc).__name__,
            **meta,
        )
        raise

    latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
    extra_metrics: dict[str, Any] = dict(meta)
    resolved_model = model
    if isinstance(result, dict):
        if "input_tokens" in result:
            extra_metrics["input_tokens"] = int(result["input_tokens"])
        if "output_tokens" in result:
            extra_metrics["output_tokens"] = int(result["output_tokens"])
        if "cost_usd" in result:
            extra_metrics["cost_usd"] = float(result["cost_usd"])
        if result.get("model"):
            resolved_model = str(result["model"])

    log_event(
        "model_call",
        level="INFO",
        service=service or game,
        request_id=request_id,
        player_id=player_id,
        game=game,
        game_id=game_id,
        step=step,
        outcome="ok",
        stream=stream,
        model=resolved_model,
        latency_ms=latency_ms,
        **extra_metrics,
    )
    return result


__all__ = [
    "SERVICE_NAME",
    "NEVER_LOG",
    "MAX_FIELD_LENGTH",
    "new_request_id",
    "clean_fields",
    "log_event",
    "timed_model_call",
]
