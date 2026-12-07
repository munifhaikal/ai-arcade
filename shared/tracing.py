"""Optional, metadata-only Langfuse export for all three games."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import queue
import re
import threading
import uuid
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from dotenv import dotenv_values

_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
_PENDING: queue.Queue[tuple[str, str, dict]] = queue.Queue(maxsize=128)
_LOCK = threading.Lock()
_WORKER: threading.Thread | None = None
_LOGGER = logging.getLogger(__name__)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _source() -> dict:
    # Use the project's own values when running from the source checkout.
    # Containers receive those same settings from the Arcade startup script.
    return dotenv_values(_ENV_FILE, interpolate=False) if _ENV_FILE.is_file() else dict(os.environ)


def _settings(prefix: str = "LANGFUSE") -> tuple[str, str] | None:
    source = _source()
    public_key = (source.get(f"{prefix}_PUBLIC_KEY") or "").strip()
    secret_key = (source.get(f"{prefix}_SECRET_KEY") or "").strip()
    if not public_key or not secret_key:
        return None
    base = (source.get(f"{prefix}_BASE_URL") or source.get("LANGFUSE_BASE_URL") or "").strip()
    base = base or (source.get("LANGFUSE_HOST") or "").strip() or "https://cloud.langfuse.com"
    try:
        url = urlsplit(base)
        docker = os.environ.get("ARCADE_LANGFUSE_DOCKER") == "true"
        loopback = url.hostname in _LOOPBACK_HOSTS
        local_http = url.scheme == "http" and (loopback or (docker and url.hostname == "host.docker.internal"))
        if (
            not url.hostname or (url.scheme != "https" and not local_http)
            or url.username or url.password or url.query or url.fragment
        ):
            return None
        if docker and loopback:
            # The local Langfuse service listens on the Docker host.
            host = f"host.docker.internal:{url.port}" if url.port is not None else "host.docker.internal"
            base = urlunsplit(url._replace(netloc=host))
    except ValueError:
        return None
    auth = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode("ascii")
    return f"{base.rstrip('/')}/api/public/otel/v1/traces", auth


def _attribute(key: str, value: str) -> dict:
    return {"key": key, "value": {"stringValue": value}}


def _payload(call: dict) -> dict:
    request_id = call["request_id"]
    trace_id = (
        hashlib.sha256(request_id.encode()).hexdigest()[:32]
        if re.fullmatch(r"req_[a-f0-9]{12}", request_id)
        else uuid.uuid4().hex
    )
    attributes = [
        _attribute("langfuse.observation.type", "generation"),
        _attribute("langfuse.observation.model.name", call["model"]),
        _attribute("langfuse.observation.usage_details", json.dumps({
            "input": call["input_tokens"],
            "output": call["output_tokens"],
        })),
        _attribute("langfuse.observation.cost_details", json.dumps({"total": call["cost_usd"]})),
        _attribute("langfuse.observation.metadata.retries", str(call["retries"])),
    ]
    if re.fullmatch(r"req_[a-f0-9]{12}", request_id):
        attributes.append(_attribute("langfuse.trace.metadata.request_id", request_id))
    span = {
        "traceId": trace_id,
        "spanId": uuid.uuid4().hex[:16],
        "name": f"{call['game']}.{call['step']}",
        "kind": 3,
        "startTimeUnixNano": str(int(call["started"] * 1_000_000_000)),
        "endTimeUnixNano": str(int(call["ended"] * 1_000_000_000)),
        "attributes": attributes,
        "status": {"code": 1 if call["outcome"] == "ok" else 2},
    }
    return {"resourceSpans": [{
        "resource": {"attributes": [_attribute("service.name", f"ai-arcade-{call['game']}")]},
        "scopeSpans": [{"scope": {"name": "ai-arcade"}, "spans": [span]}],
    }]}


def _export() -> None:
    opener = build_opener(_NoRedirect)
    reported_failure = False
    while True:
        endpoint, auth, payload = _PENDING.get()
        try:
            request = Request(
                endpoint,
                data=json.dumps(payload).encode(),
                headers={
                    "Authorization": f"Basic {auth}",
                    "Content-Type": "application/json",
                    "x-langfuse-ingestion-version": "4",
                },
                method="POST",
            )
            with opener.open(request, timeout=3):
                reported_failure = False
        except (OSError, ValueError, URLError):
            if not reported_failure:
                _LOGGER.warning("Could not send traces to Langfuse. Check its address and project keys.")
                reported_failure = True
        finally:
            _PENDING.task_done()


# ---------------------------------------------------------------------------------------------
# Opt-in prompt-and-reply capture (developer debugging only).
#
# Routine traces above carry metadata only. When a developer sets LANGFUSE_CAPTURE_PROMPTS=true AND
# provides keys for a *separate* private Langfuse project (LANGFUSE_PRIVATE_PUBLIC_KEY /
# LANGFUSE_PRIVATE_SECRET_KEY), the redacted prompt and reply of each model call are sent to that
# project only. Access to it is limited to developers and its retention is short (see PRODUCTION.md).
# Answer keys, the mystery solution, secrets and personal data are kept out by construction and by
# the redaction below. Nothing here is ever written to the application logs.
# ---------------------------------------------------------------------------------------------

MAX_CAPTURE_CHARS = 6000
_REDACTIONS = (
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[email]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), "[token]"),
    (re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_-]{16,}"), "[key]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), "[key]"),
    (re.compile(r"\b(lf_sk|lf_pk|sk-lf|pk-lf)-[A-Za-z0-9-]{8,}"), "[key]"),
    # Secret assignments: password=..., "token": "...", and the same inside JSON nested in a message
    # string, where the quotes arrive escaped (\"token\": \"...\"). The value, with its quotes, is replaced.
    (
        re.compile(
            r'(?i)((?:\\?")?(?:password|api[_-]?key|secret|authorization|cookie|token)(?:\\?")?\s*[:=]\s*)'
            r'(?:\\?"[^"\\]*\\?"|[^\s,}"\\]+)'
        ),
        r"\1[redacted]",
    ),
    # The quiz answer key, wherever it appears in JSON, including JSON nested inside a message string.
    (re.compile(r'(\\?"correct\\?"\s*:\s*)-?\d+'), r"\1[hidden]"),
)


def capture_enabled() -> bool:
    source = _source()
    if (source.get("LANGFUSE_CAPTURE_PROMPTS") or "").strip().lower() not in {"1", "true", "yes", "on"}:
        return False
    private = _settings("LANGFUSE_PRIVATE")
    routine = _settings("LANGFUSE")
    # Refuse to send prompts to the routine project: the private keys must belong to another project.
    return private is not None and (routine is None or private[1] != routine[1])


def redact(text: object) -> str:
    value = text if isinstance(text, str) else json.dumps(text, default=str, ensure_ascii=False)
    for pattern, replacement in _REDACTIONS:
        value = pattern.sub(replacement, value)
    if len(value) > MAX_CAPTURE_CHARS:
        value = value[:MAX_CAPTURE_CHARS] + f"... [{len(value) - MAX_CAPTURE_CHARS} more characters cut]"
    return value


def capture_io(
    game: str,
    step: str,
    *,
    request_id: str,
    model: str,
    prompt: object,
    reply: object,
    started: float,
    ended: float,
) -> None:
    """Send one redacted prompt/reply pair to the private developer project, if enabled."""
    try:
        if not capture_enabled():
            return
        settings = _settings("LANGFUSE_PRIVATE")
        if settings is None:
            return
        call = {
            "request_id": request_id or "",
            "model": model,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
            "retries": 0,
            "game": game,
            "step": step,
            "started": started,
            "ended": ended,
            "outcome": "ok",
        }
        payload = _payload(call)
        span = payload["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        span["attributes"] += [
            _attribute("langfuse.observation.input", redact(prompt)),
            _attribute("langfuse.observation.output", redact(reply)),
            _attribute("langfuse.trace.metadata.capture", "developer-private"),
        ]
        _enqueue(settings, payload)
    except Exception:  # pragma: no cover - debugging capture must never affect gameplay
        _LOGGER.warning("Prompt capture skipped.")


def _enqueue(settings: tuple[str, str], payload: dict) -> None:
    global _WORKER
    with _LOCK:
        if _WORKER is None or not _WORKER.is_alive():
            _WORKER = threading.Thread(target=_export, name="langfuse-export", daemon=True)
            try:
                _WORKER.start()
            except RuntimeError:
                _LOGGER.warning("Could not start Langfuse tracing.")
                return
    try:
        _PENDING.put_nowait((*settings, payload))
    except queue.Full:
        pass


def record_call(call: dict) -> None:
    """Queue a Langfuse span when configured. Gameplay never waits for the export."""
    settings = _settings()
    if settings is None:
        return
    _enqueue(settings, _payload(call))
