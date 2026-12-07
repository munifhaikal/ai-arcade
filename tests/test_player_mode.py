"""Tests for Player build static SPA serving, setup flow, streaming, and clean launcher shutdown."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_PUBLIC = ROOT_DIR / "app" / ".output" / "public"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_player_static_build_setup_gameplay_and_clean_shutdown(tmp_path: Path) -> None:
    if not STATIC_PUBLIC.is_dir():
        pytest.skip("Static Nuxt output missing; run 'npm run generate' inside app/ first.")

    data_dir = tmp_path / "player_data"
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    venv_py = ROOT_DIR / ".venv" / "Scripts" / "python.exe"
    if not venv_py.exists():
        venv_py = ROOT_DIR / ".venv" / "bin" / "python"

    log_file = tmp_path / "launcher.log"
    with log_file.open("w", encoding="utf-8") as log_fh:
        proc = subprocess.Popen(
            [
                str(venv_py),
                str(ROOT_DIR / "launcher.py"),
                "--no-browser",
                "--port",
                str(port),
                "--data-dir",
                str(data_dir),
            ],
            cwd=ROOT_DIR,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            text=True,
        )

        try:
            # Wait for launcher + all 4 services (gateway starts after game services are healthy)
            deadline = time.monotonic() + 60.0
            ready = False
            while time.monotonic() < deadline:
                assert proc.poll() is None, f"Launcher exited early:\n{log_file.read_text(encoding='utf-8')}"
                try:
                    r = httpx.get(f"{base_url}/api/health", timeout=1.5)
                    if r.status_code == 200:
                        ready = True
                        break
                except httpx.RequestError:
                    pass
                time.sleep(0.2)
            assert ready, f"Player launcher did not become ready within 60s:\n{log_file.read_text(encoding='utf-8')}"

            with httpx.Client(base_url=base_url, timeout=20.0) as client:
                # 1. Initial unconfigured setup status & HTML pages
                r_status = client.get("/api/setup/status")
                assert r_status.status_code == 200
                status_json = r_status.json()
                assert status_json["player_mode"] is True
                assert status_json["configured"] is False
                assert status_json["reset_email_enabled"] is False

                for route in (
                    "/",
                    "/setup",
                    "/account",
                    "/login",
                    "/games/mystery",
                    "/games/kitchen",
                    "/games/quiz",
                    "/games/mystery/leaderboard",
                    "/images/arcade-homepage.png",
                    "/audio/lobby.wav",
                    "/audio/mansion.wav",
                    "/audio/kitchen.wav",
                    "/audio/quiz.wav",
                ):
                    r_page = client.get(route)
                    assert r_page.status_code == 200, f"Static route {route} failed with {r_page.status_code}"

                # 2. Test key + save practice mode configuration dynamically (no restart needed)
                r_test = client.post("/api/setup/test-key", json={"provider": "fake"})
                assert r_test.status_code == 200
                assert r_test.json()["ok"] is True

                r_save = client.post("/api/setup/save", json={"provider": "fake", "model": "fake"})
                assert r_save.status_code == 200
                assert r_save.json()["status"]["configured"] is True
                settings_file = data_dir / "player_settings.json"
                assert settings_file.exists()
                saved = json.loads(settings_file.read_text(encoding="utf-8"))
                assert saved["LLM_PROVIDER"] == "fake"
                assert saved["RESET_EMAIL_ENABLED"] == "false"

                # 3. Verify reset-off behavior returns generic safe message
                r_forgot = client.post("/api/auth/forgot", json={"email": "player@example.com"})
                assert r_forgot.status_code == 200
                assert r_forgot.json()["reset_enabled"] is False

                # 4. Register, login cookies, /api/me, Mystery SSE stream, Kitchen & Quiz play
                r_reg = client.post(
                    "/api/auth/register",
                    json={
                        "email": "solo_player@example.com",
                        "username": "solo_player",
                        "password": "PlayerPassword!123",
                        "password_again": "PlayerPassword!123",
                    },
                )
                assert r_reg.status_code == 201
                assert client.get("/api/me").status_code == 200

                r_mys = client.post("/api/games/mystery/games", json={})
                assert r_mys.status_code == 200
                gid = r_mys.json()["id"]

                # Verify SSE streaming through FastAPI gateway in Player mode
                stream_chunks: list[str] = []
                with client.stream(
                    "POST",
                    f"/api/games/mystery/games/{gid}/ask",
                    headers={"Accept": "text/event-stream"},
                    json={"suspect": "s1", "question": "Where were you last night?"},
                ) as stream_resp:
                    assert stream_resp.status_code == 200
                    for line in stream_resp.iter_lines():
                        if line:
                            stream_chunks.append(line)
                joined_sse = "\n".join(stream_chunks)
                assert "event: chunk" in joined_sse
                assert "event: done" in joined_sse

                # Kitchen draft + cook + poll
                oid = client.post("/api/games/kitchen/orders").json()["id"]
                r_cook = client.post(
                    f"/api/games/kitchen/orders/{oid}/cook",
                    json={"ingredients": ["tomato", "basil", "garlic"], "allergies": [], "servings": 2},
                )
                assert r_cook.status_code == 200
                poll_deadline = time.monotonic() + 15.0
                final_kit = {}
                while time.monotonic() < poll_deadline:
                    final_kit = client.get(f"/api/games/kitchen/orders/{oid}").json()
                    if final_kit.get("status") in ("served", "refused", "failed"):
                        break
                    time.sleep(0.05)
                assert final_kit.get("status") == "served"

                # Quiz round 1 create + answer
                r_quz = client.post("/api/games/quiz/games", json={"topic": "Science"})
                assert r_quz.status_code == 200
                qid = r_quz.json()["id"]
                r_ans = client.post(f"/api/games/quiz/games/{qid}/answer", json={"round": 1, "choice": 0})
                assert r_ans.status_code == 200
                assert r_ans.json()["round_open"] is False
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)

    # Confirm the listening port was cleanly freed with zero orphan gateway process
    time.sleep(0.2)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        assert probe.connect_ex(("127.0.0.1", port)) != 0
