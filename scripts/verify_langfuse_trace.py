"""Play one real Arcade action and confirm its Langfuse trace matches the gateway and game logs.

Usage (stack running, Langfuse keys in .env):
    .venv/Scripts/python.exe scripts/verify_langfuse_trace.py https://localhost:8443 <caddy-root.crt> docs/evidence/langfuse_trace.json

The Langfuse keys are read from .env and never printed or written to the output.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def compose_logs(service: str) -> list[dict]:
    files = ["-f", "docker-compose.yml"]
    if (ROOT / "docker-compose.https.yml").exists():
        files += ["-f", "docker-compose.https.yml"]
    out = subprocess.run(
        ["docker", "compose", *files, "logs", "--no-log-prefix", "--since", "10m", service],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stdout
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    return rows


def main(base: str, ca_file: str, out_path: str) -> int:
    env = dotenv_values(ROOT / ".env")
    lf_base = (env.get("LANGFUSE_BASE_URL") or env.get("LANGFUSE_HOST") or "").rstrip("/")
    auth = (env.get("LANGFUSE_PUBLIC_KEY") or "", env.get("LANGFUSE_SECRET_KEY") or "")
    report: dict = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "arcade": base, "langfuse": lf_base}

    tag = secrets.token_hex(4)
    pw = f"Trace-{secrets.token_urlsafe(12)}!"
    with httpx.Client(base_url=base, verify=ca_file or True, timeout=30.0) as c:
        c.post("/api/auth/register", json={"email": f"trace-{tag}@example.com", "username": f"trace_{tag}",
                                           "password": pw, "password_again": pw}).raise_for_status()
        game_id = c.post("/api/games/mystery/games", json={}).json()["id"]
        r = c.post(f"/api/games/mystery/games/{game_id}/ask",
                   json={"suspect": "s1", "question": "Where were you when the lights went out?"})
        r.raise_for_status()
        request_id = r.headers["x-request-id"]
    trace_id = hashlib.sha256(request_id.encode()).hexdigest()[:32]
    report.update({"request_id": request_id, "expected_trace_id": trace_id, "action": "POST /api/games/mystery/games/{id}/ask"})

    # Langfuse v4 (events_only mode) serves reads through the v2 observations API.
    observations: list[dict] = []
    for _ in range(30):
        resp = httpx.get(
            f"{lf_base}/api/public/v2/observations",
            params={"traceId": trace_id, "fields": "core,basic,usage,metadata,model,io"},
            auth=auth,
            timeout=10,
        )
        if resp.status_code == 200 and resp.json().get("data"):
            observations = resp.json()["data"]
            break
        time.sleep(2)
    checks: dict[str, bool] = {"trace found in Langfuse by request-derived ID": bool(observations)}
    if observations:
        report["langfuse_trace"] = {
            "trace_id": trace_id,
            "observations": [
                {
                    "name": o.get("name"),
                    "type": o.get("type"),
                    "service": (o.get("metadata") or {}).get("resourceAttributes.service.name"),
                    "metadata_request_id": (o.get("metadata") or {}).get("request_id"),
                    "model": (o.get("metadata") or {}).get("attributes.langfuse.observation.model.name"),
                    "usage": o.get("usageDetails"),
                    "has_input": o.get("input") not in (None, "", {}),
                    "has_output": o.get("output") not in (None, "", {}),
                }
                for o in observations
            ],
        }
        obs = report["langfuse_trace"]["observations"]
        checks["observation metadata carries the same request_id"] = all(o["metadata_request_id"] == request_id for o in obs)
        checks["generation span for mystery.interrogate"] = any(o["name"] == "mystery.interrogate" for o in obs)
        checks["no prompt or reply text in the routine trace"] = not any(o["has_input"] or o["has_output"] for o in obs)

    gw = [row for row in compose_logs("gateway") if row.get("request_id") == request_id]
    my = [row for row in compose_logs("mystery") if row.get("request_id") == request_id]
    report["gateway_log_events"] = sorted({row.get("event", "") for row in gw})
    report["mystery_log_events"] = sorted({row.get("event", "") for row in my})
    checks["gateway log has the request_id"] = bool(gw)
    checks["mystery log has the request_id"] = bool(my)
    leaked = [row for row in gw + my if "lights went out" in json.dumps(row)]
    checks["routine logs exclude the player's question text"] = not leaked

    report["checks"] = checks
    report["passed"] = all(checks.values())
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(report, indent=2), encoding="utf-8")
    for name, ok in checks.items():
        print(("PASS " if ok else "FAIL ") + name)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3]))
