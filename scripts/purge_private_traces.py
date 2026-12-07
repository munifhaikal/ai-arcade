"""Enforce short retention on the private prompt-capture project: delete traces older than N days.

Self-hosted Langfuse only offers built-in project retention in its Enterprise Edition, so this job
does it through the public API. It uses only the LANGFUSE_PRIVATE_* keys and refuses to run if they
match the routine project's keys, so it can never delete routine metadata traces.

Usage (run daily, e.g. from Windows Task Scheduler or cron):
    .venv/Scripts/python.exe scripts/purge_private_traces.py            # delete traces older than 7 days
    .venv/Scripts/python.exe scripts/purge_private_traces.py --dry-run  # only count them
    .venv/Scripts/python.exe scripts/purge_private_traces.py --days 3
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
BATCH = 100


def private_settings() -> tuple[str, tuple[str, str]]:
    env = dotenv_values(ROOT / ".env", interpolate=False)
    public = (env.get("LANGFUSE_PRIVATE_PUBLIC_KEY") or "").strip()
    secret = (env.get("LANGFUSE_PRIVATE_SECRET_KEY") or "").strip()
    if not public or not secret:
        raise SystemExit("LANGFUSE_PRIVATE_PUBLIC_KEY / LANGFUSE_PRIVATE_SECRET_KEY are not set in .env.")
    if secret == (env.get("LANGFUSE_SECRET_KEY") or "").strip():
        raise SystemExit("The private keys match the routine project's keys. Refusing to delete anything.")
    base = (env.get("LANGFUSE_PRIVATE_BASE_URL") or env.get("LANGFUSE_BASE_URL") or "").strip().rstrip("/")
    if not base:
        raise SystemExit("Set LANGFUSE_PRIVATE_BASE_URL (or LANGFUSE_BASE_URL) in .env.")
    return base, (public, secret)


def old_trace_ids(client: httpx.Client, cutoff: datetime) -> list[str]:
    trace_ids: set[str] = set()
    cursor = None
    while True:
        params = {"fields": "core", "limit": BATCH, "toStartTime": cutoff.isoformat().replace("+00:00", "Z")}
        if cursor:
            params["cursor"] = cursor
        resp = client.get("/api/public/v2/observations", params=params)
        resp.raise_for_status()
        body = resp.json()
        trace_ids.update(o["traceId"] for o in body.get("data", []) if o.get("traceId"))
        cursor = (body.get("meta") or {}).get("cursor")
        if not cursor or not body.get("data"):
            return sorted(trace_ids)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.days < 1:
        raise SystemExit("--days must be at least 1.")

    base, auth = private_settings()
    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
    with httpx.Client(base_url=base, auth=auth, timeout=30) as client:
        project = [p["name"] for p in client.get("/api/public/projects").json().get("data", [])]
        ids = old_trace_ids(client, cutoff)
        print(f"Project {project}: {len(ids)} trace(s) older than {args.days} days (before {cutoff:%Y-%m-%d %H:%M} UTC).")
        if args.dry_run or not ids:
            return 0
        for start in range(0, len(ids), BATCH):
            client.request("DELETE", "/api/public/traces", json={"traceIds": ids[start:start + BATCH]}).raise_for_status()
        print(f"Deleted {len(ids)} trace(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
