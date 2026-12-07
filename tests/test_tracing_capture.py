"""Opt-in private prompt capture: off by default, refuses the routine project, redacts secrets."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared import tracing

ROUTINE = {
    "LANGFUSE_PUBLIC_KEY": "pk-lf-routine-0000",
    "LANGFUSE_SECRET_KEY": "sk-lf-routine-0000",
    "LANGFUSE_BASE_URL": "http://localhost:3000",
}
PRIVATE = {
    "LANGFUSE_PRIVATE_PUBLIC_KEY": "pk-lf-private-1111",
    "LANGFUSE_PRIVATE_SECRET_KEY": "sk-lf-private-1111",
}


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[tuple[str, str], dict]]:
    out: list[tuple[tuple[str, str], dict]] = []
    monkeypatch.setattr(tracing, "_enqueue", lambda settings, payload: out.append((settings, payload)))
    return out


def _use(monkeypatch: pytest.MonkeyPatch, values: dict) -> None:
    monkeypatch.setattr(tracing, "_source", lambda: dict(values))


def _capture() -> None:
    now = time.time()
    tracing.capture_io(
        "quiz", "adk", request_id="req_0123456789ab", model="fake",
        prompt=[{"role": "user", "content": "Mail me at player@example.com"}],
        reply='{"question": "Q?", "options": ["a", "b", "c", "d"], "correct": 2}',
        started=now, ended=now,
    )


def _attrs(payload: dict) -> dict[str, str]:
    span = payload["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    return {a["key"]: a["value"]["stringValue"] for a in span["attributes"]}


def test_capture_is_off_by_default(monkeypatch, sent) -> None:
    _use(monkeypatch, {**ROUTINE, **PRIVATE})  # keys present, but the switch is not set
    assert tracing.capture_enabled() is False
    _capture()
    assert sent == []


def test_capture_refuses_routine_project_keys(monkeypatch, sent) -> None:
    _use(monkeypatch, {
        **ROUTINE,
        "LANGFUSE_CAPTURE_PROMPTS": "true",
        "LANGFUSE_PRIVATE_PUBLIC_KEY": ROUTINE["LANGFUSE_PUBLIC_KEY"],
        "LANGFUSE_PRIVATE_SECRET_KEY": ROUTINE["LANGFUSE_SECRET_KEY"],
    })
    assert tracing.capture_enabled() is False
    _capture()
    assert sent == []


def test_capture_needs_private_keys(monkeypatch, sent) -> None:
    _use(monkeypatch, {**ROUTINE, "LANGFUSE_CAPTURE_PROMPTS": "true"})
    assert tracing.capture_enabled() is False


def test_capture_sends_redacted_io_to_private_project_only(monkeypatch, sent) -> None:
    _use(monkeypatch, {**ROUTINE, **PRIVATE, "LANGFUSE_CAPTURE_PROMPTS": "true"})
    assert tracing.capture_enabled() is True
    _capture()
    assert len(sent) == 1
    settings, payload = sent[0]
    assert settings == tracing._settings("LANGFUSE_PRIVATE")
    assert settings != tracing._settings("LANGFUSE")
    attrs = _attrs(payload)
    assert attrs["langfuse.trace.metadata.capture"] == "developer-private"
    assert "player@example.com" not in attrs["langfuse.observation.input"]
    assert "[email]" in attrs["langfuse.observation.input"]
    assert '"correct": [hidden]' in attrs["langfuse.observation.output"]


def test_redaction_hides_keys_tokens_and_answers() -> None:
    text = (
        "key sk-abcdefghijklmnopqrstuvwx google AIza" + "B" * 35
        + " jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTYifQ.c2lnbmF0dXJlMTIz"
        + ' password=hunter2 "correct": 3 lf sk-lf-1234abcd-5678'
    )
    out = tracing.redact(text)
    for secret in ("sk-abcdefghijklmnopqrstuvwx", "AIza", "eyJhbGci", "hunter2", "sk-lf-1234abcd"):
        assert secret not in out
    assert '"correct": [hidden]' in out


def test_redaction_truncates_long_text() -> None:
    out = tracing.redact("x" * (tracing.MAX_CAPTURE_CHARS + 50))
    assert out.endswith("[50 more characters cut]")


def test_routine_traces_never_carry_prompts(monkeypatch, sent) -> None:
    _use(monkeypatch, {**ROUTINE, **PRIVATE, "LANGFUSE_CAPTURE_PROMPTS": "true"})
    now = time.time()
    tracing.record_call({
        "request_id": "req_0123456789ab", "model": "fake", "input_tokens": 3, "output_tokens": 4,
        "cost_usd": 0.0, "retries": 0, "game": "mystery", "step": "interrogate",
        "started": now, "ended": now, "outcome": "ok",
    })
    settings, payload = sent[0]
    assert settings == tracing._settings("LANGFUSE")
    attrs = _attrs(payload)
    assert "langfuse.observation.input" not in attrs
    assert "langfuse.observation.output" not in attrs


def test_redaction_covers_json_nested_in_message_strings() -> None:
    """Prompts are message lists, so JSON inside a message arrives with escaped quotes."""
    messages = [{"role": "user", "content": 'key {"correct": 2} {"token": "abc123xyz"} {"password": "hunter2"}'}]
    out = tracing.redact(messages)
    assert '\\"correct\\": [hidden]' in out
    for secret in ('\\"correct\\": 2', "abc123xyz", "hunter2"):
        assert secret not in out
