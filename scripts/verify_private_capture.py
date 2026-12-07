"""Prove the opt-in private prompt capture end to end against self-hosted Langfuse.

Runs one Midnight Mansion interrogation through the real model-call code in Practice mode, with a
synthetic player question that contains an email, an API-key-shaped string and an answer key. Then:

* the private project (LANGFUSE_PRIVATE_* keys) must hold the redacted prompt and reply;
* the routine project (LANGFUSE_* keys) must hold the same call as metadata only, with no prompt.

The capture switch is turned on for this process only, so a running arcade is not affected.
Keys are read from .env and never printed or written to the output.

Usage (Langfuse running, both key pairs in .env), with the Mystery service's environment:
    mystery/.venv/Scripts/python.exe scripts/verify_private_capture.py docs/evidence/private_capture_proof.json
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["LLM_PROVIDER"] = "fake"

from shared import tracing  # noqa: E402

PROBE_EMAIL = "probe.player@example.com"
PROBE_KEY = "sk-probe" + "0123456789abcdefghij"
PROBE_ANSWER = '{"correct": 2}'


def observations(base: str, auth: tuple[str, str], trace_id: str, deadline: float) -> list[dict]:
    while time.time() < deadline:
        resp = httpx.get(
            f"{base}/api/public/v2/observations",
            params={"traceId": trace_id, "fields": "core,basic,metadata,model,io"},
            auth=auth,
            timeout=10,
        )
        if resp.status_code == 200 and resp.json().get("data"):
            return resp.json()["data"]
        time.sleep(2)
    return []


def main() -> int:
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs/evidence/private_capture_proof.json"
    source = tracing._source()
    enabled = dict(source, LANGFUSE_CAPTURE_PROMPTS="true")
    tracing._source = lambda: dict(enabled)  # switch on for this process only
    if not tracing.capture_enabled():
        print("Capture is refused: set LANGFUSE_PRIVATE_* keys for a separate project in .env.")
        return 1

    from mystery import llm  # imported after the switch so every call sees it

    request_id = "req_" + secrets.token_hex(6)
    trace_id = hashlib.sha256(request_id.encode()).hexdigest()[:32]
    question = (
        f"Where were you at 22:45? (synthetic probe: I am {PROBE_EMAIL}, "
        f"my key is {PROBE_KEY}, answer key {PROBE_ANSWER})"
    )
    llm.ask_model(
        "You are a suspect in Midnight Mansion. Answer in character from public case facts only.",
        question,
        step="interrogate",
        request_id=request_id,
        player_id="probe",
    )
    tracing._PENDING.join()  # wait until both spans were sent

    def keys(prefix: str) -> tuple[str, tuple[str, str]]:
        base = (source.get(f"{prefix}_BASE_URL") or source.get("LANGFUSE_BASE_URL") or "").rstrip("/")
        return base, (source[f"{prefix}_PUBLIC_KEY"].strip(), source[f"{prefix}_SECRET_KEY"].strip())

    deadline = time.time() + 90
    p_base, p_auth = keys("LANGFUSE_PRIVATE")
    r_base, r_auth = keys("LANGFUSE")
    private = observations(p_base, p_auth, trace_id, deadline)
    routine = observations(r_base, r_auth, trace_id, deadline)
    projects = {
        "private": [p["name"] for p in httpx.get(f"{p_base}/api/public/projects", auth=p_auth, timeout=10).json()["data"]],
        "routine": [p["name"] for p in httpx.get(f"{r_base}/api/public/projects", auth=r_auth, timeout=10).json()["data"]],
    }

    p_obs = private[0] if private else {}
    r_obs = routine[0] if routine else {}
    p_in, p_out = str(p_obs.get("input") or ""), str(p_obs.get("output") or "")
    checks = {
        "private and routine keys belong to different projects": projects["private"] != projects["routine"],
        "private project received the call": bool(private),
        "private capture holds the prompt and reply": bool(p_in) and bool(p_out),
        "private capture is marked developer-private": "developer-private" in json.dumps(p_obs.get("metadata") or {}),
        "email redacted in capture": PROBE_EMAIL not in p_in and "[email]" in p_in,
        "API-key-shaped string redacted in capture": PROBE_KEY not in p_in and "[key]" in p_in,
        "answer key hidden in capture": not re.search(r'correct\\*"\s*:\s*\d', p_in) and "[hidden]" in p_in,
        "routine project received the same call": bool(routine),
        "routine trace has no prompt or reply": bool(routine) and not r_obs.get("input") and not r_obs.get("output"),
    }
    report = {
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "request_id": request_id,
        "trace_id": trace_id,
        "model": "fake (Practice mode)",
        "projects": projects,
        "private_observation": {
            "name": p_obs.get("name"),
            "input_redacted": p_in[:600],
            "output": p_out[:300],
            "metadata": p_obs.get("metadata"),
        },
        "routine_observation": {
            "name": r_obs.get("name"),
            "has_input": bool(r_obs.get("input")),
            "has_output": bool(r_obs.get("output")),
        },
        "checks": checks,
        "passed": all(checks.values()),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    for name, ok in checks.items():
        print(("PASS " if ok else "FAIL ") + name)
    print(f"Wrote {out_path}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
