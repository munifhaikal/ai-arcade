"""Live check of the daily model-token budget through the real gateway (Practice mode).

Start the stack with a small budget first, for example:
    $env:LLM_PROVIDER='fake'; $env:DAILY_MODEL_TOKENS='2500'; docker compose up -d --build
Then run:
    .venv/Scripts/python.exe scripts/verify_budget_live.py http://127.0.0.1:3100 docs/evidence/budget_live_check.json

Two disposable @example.com accounts are created. No credentials or cookies are written to the output.
"""

from __future__ import annotations

import json
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx


def player(base: str) -> httpx.Client:
    client = httpx.Client(base_url=base, timeout=30.0)
    tag = secrets.token_hex(4)
    pw = f"Budget-{secrets.token_urlsafe(12)}!"
    r = client.post(
        "/api/auth/register",
        json={"email": f"budget-{tag}@example.com", "username": f"budget_{tag}", "password": pw, "password_again": pw},
    )
    r.raise_for_status()
    return client


def main(base: str, out_path: str) -> int:
    report: dict = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "endpoint": base, "steps": []}
    checks: dict[str, bool] = {}
    a, b = player(base), player(base)
    limit = a.get("/api/account/budget").json()["limit"]
    report["daily_model_tokens"] = limit

    game = a.post("/api/games/mystery/games", json={})
    report["steps"].append({"player": "A", "action": "mystery new game", "status": game.status_code})
    game_id = game.json()["id"]

    refused = None
    for i in range(1, 30):
        r = a.post(f"/api/games/mystery/games/{game_id}/ask", json={"suspect": "s1", "question": f"Where were you at {i} o'clock?"})
        used = a.get("/api/account/budget").json()["used"]
        report["steps"].append({"player": "A", "action": f"mystery ask {i}", "status": r.status_code, "budget_used_after": used})
        if r.status_code == 429:
            refused = r
            break
        if r.status_code != 200:
            report["steps"][-1]["body"] = r.json()
            break

    checks["A eventually refused with 429"] = refused is not None
    if refused is not None:
        body = refused.json()
        retry = refused.headers.get("Retry-After", "")
        report["refusal"] = {
            "status": refused.status_code,
            "retry_after_header": retry,
            "code": body.get("error", {}).get("code"),
            "message": body.get("error", {}).get("message"),
        }
        checks["Retry-After header present (seconds to UTC midnight)"] = retry.isdigit() and 1 <= int(retry) <= 86400
        checks["error code is daily_budget_reached"] = report["refusal"]["code"] == "daily_budget_reached"
        state = a.get(f"/api/games/mystery/games/{game_id}").json()
        report["mystery_questions_used_after_refusal"] = state.get("questions_used")

    usage_a = a.get("/api/account/budget").json()
    report["budget_A"] = usage_a
    checks["A's committed usage never exceeds the limit"] = usage_a["used"] <= limit

    # Quiz: keep playing (new game, then answers that trigger the 5-member parallel panel) until refused.
    # Small Practice-mode calls can still fit in what Mystery left over, so a 200 here is expected at first.
    quiz_refused = False
    quiz_id = None
    for i in range(1, 8):
        if quiz_id is None:
            r = a.post("/api/games/quiz/games", json={"topic": "Science"})
            label = "quiz new game"
            if r.status_code == 200:
                quiz_id = r.json()["id"]
        else:
            r = a.post(f"/api/games/quiz/games/{quiz_id}/answer", json={"choice": 0})
            label = "quiz answer (runs parallel panel)"
            if r.status_code == 409:
                r = a.post(f"/api/games/quiz/games/{quiz_id}/next", json={})
                label = "quiz next round"
        err = r.json().get("error", {}) if r.status_code != 200 else {}
        report["steps"].append({"player": "A", "action": f"{label} #{i}", "status": r.status_code, "code": err.get("code"),
                                "budget_used_after": a.get("/api/account/budget").json()["used"]})
        if r.status_code == 429:
            quiz_refused = err.get("code") == "daily_budget_reached" and r.headers.get("Retry-After", "").isdigit()
            break
    checks["the same budget covers Quiz, including the parallel panel"] = quiz_refused

    # Kitchen: the cooking job runs in a background thread; it must stop with the budget reason.
    kitchen_refused = False
    for i in range(1, 4):
        order_id = a.post("/api/games/kitchen/orders", json={}).json()["id"]
        cook = a.post(
            f"/api/games/kitchen/orders/{order_id}/cook",
            json={"ingredients": ["carrot", "ginger"], "allergies": []},
        )
        final = {}
        for _ in range(60):
            final = a.get(f"/api/games/kitchen/orders/{order_id}").json()
            if final.get("status") in ("served", "refused", "failed"):
                break
            time.sleep(0.5)
        report["steps"].append(
            {
                "player": "A",
                "action": f"kitchen background cook #{i}",
                "cook_status": cook.status_code,
                "job_status": final.get("status"),
                "job_error": final.get("error"),
                "budget_used_after": a.get("/api/account/budget").json()["used"],
            }
        )
        if final.get("status") == "failed":
            kitchen_refused = (final.get("error") or {}).get("code") == "daily_budget_reached"
            break
    checks["Kitchen background job refused with the budget reason"] = kitchen_refused
    usage_a = a.get("/api/account/budget").json()
    report["budget_A_final"] = usage_a
    checks["A's committed usage still within the limit after all games"] = usage_a["used"] <= limit

    usage_b_before = b.get("/api/account/budget").json()["used"]
    b_game = b.post("/api/games/mystery/games", json={}).json()["id"]
    b_ask = b.post(f"/api/games/mystery/games/{b_game}/ask", json={"suspect": "s1", "question": "Where were you?"})
    report["steps"].append({"player": "B", "action": "mystery ask 1", "status": b_ask.status_code, "budget_used_before": usage_b_before})
    checks["B has an independent budget (starts at 0, ask allowed)"] = usage_b_before == 0 and b_ask.status_code == 200

    report["checks"] = checks
    report["passed"] = all(checks.values())
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(report, indent=2), encoding="utf-8")
    for name, ok in checks.items():
        print(("PASS " if ok else "FAIL ") + name)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
