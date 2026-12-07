"""Manifest contract and live Nuxt-port-3100 full-arcade integration tests."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import httpx
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent


def test_arcade_json_manifest_matches_grader_contract() -> None:
    manifest_path = ROOT_DIR / "arcade.json"
    assert manifest_path.is_file()
    data = json.loads(manifest_path.read_text(encoding="utf-8"))

    for key in (
        "web_url",
        "health_path",
        "register",
        "login",
        "logout_path",
        "forgot",
        "me_path",
        "games",
        "internal_urls",
        "eval_command",
        "report_command",
    ):
        assert key in data, f"Missing key in arcade.json: {key}"

    assert data["web_url"] == "http://localhost:3100"
    assert set(data["games"].keys()) == {"mystery", "kitchen", "quiz"}
    for game, spec in data["games"].items():
        for field in ("new", "get", "action", "action_body", "id_field", "leaderboard"):
            assert field in spec, f"Missing {field} in arcade.json games.{game}"


def test_live_arcade_end_to_end_through_nuxt_port_3100() -> None:
    base_url = os.environ.get("ARCADE_E2E_URL", "").strip().rstrip("/")
    if not base_url:
        # Offline check when Compose is not running; live E2E runs with ARCADE_E2E_URL set.
        return

    manifest = json.loads((ROOT_DIR / "arcade.json").read_text(encoding="utf-8"))
    client = httpx.Client(base_url=base_url, timeout=15.0)

    # 1. Public login page & health check
    r_login_page = client.get("/login")
    assert r_login_page.status_code == 200
    assert "AI Arcade" in r_login_page.text

    r_health = client.get(manifest["health_path"])
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    # 2. Signed-out call to a game route is rejected with 401
    assert client.post(manifest["games"]["mystery"]["new"], json={}).status_code == 401

    # 3. Register one session via Nuxt server proxy
    reg_cfg = manifest["register"]
    unique_suffix = str(int(time.time() * 1000))[-6:]
    reg_payload = {
        reg_cfg["fields"]["email"]: f"e2e_{unique_suffix}@example.com",
        reg_cfg["fields"]["username"]: f"Arcade_{unique_suffix}",
        reg_cfg["fields"]["password"]: "StrongArcadePass!2026",
        reg_cfg["fields"]["again"]: "StrongArcadePass!2026",
    }
    r_reg = client.post(reg_cfg["path"], json=reg_payload)
    assert r_reg.status_code == 201, r_reg.text

    r_me = client.get(manifest["me_path"])
    assert r_me.status_code == 200
    assert r_me.json()["user"]["username"] == f"Arcade_{unique_suffix}"

    # 4. Midnight Mansion: new -> action_body -> get -> accuse -> confirm -> leaderboard
    mys_cfg = manifest["games"]["mystery"]
    r_mys_new = client.post(mys_cfg["new"], json={})
    assert r_mys_new.status_code == 200, r_mys_new.text
    mys_id = r_mys_new.json()[mys_cfg["id_field"]]

    r_mys_act = client.post(mys_cfg["action"].format(id=mys_id), json=mys_cfg["action_body"])
    assert r_mys_act.status_code == 200, r_mys_act.text
    assert r_mys_act.json()["questions_used"] == 1

    # Also test SSE streaming through Nuxt -> Gateway -> Mystery
    with client.stream(
        "POST",
        mys_cfg["action"].format(id=mys_id),
        headers={"Accept": "text/event-stream"},
        json={"suspect": "s2", "question": "Where were you at 22:45?"},
    ) as sse_resp:
        assert sse_resp.status_code == 200
        sse_body = "".join(sse_resp.iter_text())
        assert "event: chunk" in sse_body
        assert "event: done" in sse_body

    assert (
        client.post(
            f"/api/games/mystery/games/{mys_id}/accuse",
            json={"suspect": "s2", "weapon": "w2"},
        ).status_code
        == 200
    )
    r_mys_win = client.post(
        f"/api/games/mystery/games/{mys_id}/confirm",
        json={"confirmed": True},
    )
    assert r_mys_win.status_code == 200
    assert r_mys_win.json()["status"] == "won"

    mys_board = client.get(mys_cfg["leaderboard"]).json()
    assert mys_board["entries"][0]["username"] == f"Arcade_{unique_suffix}"

    # 5. Fridge Wars: new -> action_body -> bounded poll get -> leaderboard
    kit_cfg = manifest["games"]["kitchen"]
    r_kit_new = client.post(kit_cfg["new"], json={})
    assert r_kit_new.status_code == 200, r_kit_new.text
    kit_id = r_kit_new.json()[kit_cfg["id_field"]]

    r_kit_act = client.post(kit_cfg["action"].format(id=kit_id), json=kit_cfg["action_body"])
    assert r_kit_act.status_code == 200, r_kit_act.text

    deadline = time.monotonic() + 15.0
    kit_final = {}
    while time.monotonic() < deadline:
        r_kit_get = client.get(kit_cfg["get"].format(id=kit_id))
        assert r_kit_get.status_code == 200
        kit_final = r_kit_get.json()
        if kit_final["status"] in ("served", "refused", "failed"):
            break
        time.sleep(0.15)
    assert kit_final.get("status") == "served", kit_final

    kit_board = client.get(kit_cfg["leaderboard"]).json()
    assert kit_board["entries"][0]["username"] == f"Arcade_{unique_suffix}"

    # 6. Quiz Showdown: new -> 5 rounds -> leaderboard
    quz_cfg = manifest["games"]["quiz"]
    r_quz_new = client.post(quz_cfg["new"], json={})
    assert r_quz_new.status_code == 200, r_quz_new.text
    quz_id = r_quz_new.json()[quz_cfg["id_field"]]

    r_quz_act = client.post(quz_cfg["action"].format(id=quz_id), json=quz_cfg["action_body"])
    assert r_quz_act.status_code == 200, r_quz_act.text
    for rnd in range(2, 6):
        assert client.post(f"/api/games/quiz/games/{quz_id}/next", json={}).status_code == 200
        r_ans = client.post(
            quz_cfg["action"].format(id=quz_id),
            json={"round": rnd, "choice": 0},
        )
        assert r_ans.status_code == 200
    assert r_ans.json()["status"] == "finished"

    quz_board = client.get(quz_cfg["leaderboard"]).json()
    assert quz_board["entries"][0]["username"] == f"Arcade_{unique_suffix}"

    # 7. Cross-game isolation: register second user who plays only Quiz
    c2 = httpx.Client(base_url=base_url, timeout=15.0)
    u2_name = f"QuizOnly_{unique_suffix}"
    assert (
        c2.post(
            reg_cfg["path"],
            json={
                reg_cfg["fields"]["email"]: f"qonly_{unique_suffix}@example.com",
                reg_cfg["fields"]["username"]: u2_name,
                reg_cfg["fields"]["password"]: "StrongArcadePass!2026",
                reg_cfg["fields"]["again"]: "StrongArcadePass!2026",
            },
        ).status_code
        == 201
    )
    q2_id = c2.post(quz_cfg["new"], json={}).json()["id"]
    c2.post(quz_cfg["action"].format(id=q2_id), json={"round": 1, "choice": 0})
    for rnd in range(2, 6):
        c2.post(f"/api/games/quiz/games/{q2_id}/next", json={})
        c2.post(quz_cfg["action"].format(id=q2_id), json={"round": rnd, "choice": 0})

    mys_names = [e["username"] for e in c2.get(mys_cfg["leaderboard"]).json()["entries"]]
    assert u2_name not in mys_names
    quz_names = [e["username"] for e in c2.get(quz_cfg["leaderboard"]).json()["entries"]]
    assert u2_name in quz_names

    # 8. Sign out kills session
    assert client.post(manifest["logout_path"]).status_code == 200
    assert client.get(manifest["me_path"]).status_code == 401
