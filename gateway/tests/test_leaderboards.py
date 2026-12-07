"""Server-owned leaderboard, idempotency, isolation, and privacy tests."""

from __future__ import annotations

import httpx
from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from gateway import results
from gateway.db import User
from shared.arcade import from_gateway


def _register_user(client, email: str, username: str, password: str = "BoardPassword!123") -> None:
    resp = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "username": username,
            "password": password,
            "password_again": password,
        },
    )
    assert resp.status_code == 201, resp.text


def test_idempotent_result_recording_and_cross_game_isolation(db_engine, make_client) -> None:
    c1 = make_client()
    _register_user(c1, "detective@example.com", "Detective_A")
    c2 = make_client()
    _register_user(c2, "chef@example.com", "Chef_B")
    c3 = make_client()
    _register_user(c3, "quizzer@example.com", "Quizzer_C")

    with Session(db_engine) as db:
        u1 = db.scalar(select(User).where(User.username == "Detective_A"))
        u2 = db.scalar(select(User).where(User.username == "Chef_B"))
        u3 = db.scalar(select(User).where(User.username == "Quizzer_C"))
        assert u1 and u2 and u3

        assert results.record_result(db, u1.id, "mystery", "mys-ref-1", "won", 1, 4) is True
        # Duplicate game_ref is ignored
        assert results.record_result(db, u1.id, "mystery", "mys-ref-1", "won", 1, 4) is False

        assert results.record_result(db, u2.id, "kitchen", "kit-ref-1", "served", 9, 0) is True
        assert results.record_result(db, u3.id, "quiz", "quz-ref-1", "finished", 40, 1) is True

    mys_board = c1.get("/api/leaderboard/mystery").json()
    assert [e["username"] for e in mys_board["entries"]] == ["Detective_A"]
    assert "detective@example.com" not in str(mys_board)

    kit_board = c2.get("/api/leaderboard/kitchen").json()
    assert [e["username"] for e in kit_board["entries"]] == ["Chef_B"]

    quz_board = c3.get("/api/leaderboard/quiz").json()
    assert [e["username"] for e in quz_board["entries"]] == ["Quizzer_C"]


def test_top_ten_my_rank_outside_top_ten_and_account_delete_removal(
    db_engine, make_client, rate_limiter
) -> None:
    # Create 12 players with distinct quiz scores; register from different IPs via direct DB or reset limit
    clients = []
    for idx in range(12):
        rate_limiter.reset("register:testclient")
        cli = make_client()
        _register_user(cli, f"p{idx}@example.com", f"Player_{idx:02d}")
        clients.append(cli)

    with Session(db_engine) as db:
        for idx in range(12):
            user = db.scalar(select(User).where(User.username == f"Player_{idx:02d}"))
            assert user is not None
            # Player_11 gets lowest score (10), Player_00 gets highest (120)
            pts = (12 - idx) * 10
            results.record_result(db, user.id, "quiz", f"quz-rank-{idx}", "finished", pts, 1)

    # 12th player sees Top 10 plus their own rank (12)
    low_board = clients[11].get("/api/leaderboard/quiz").json()
    assert len(low_board["entries"]) == 10
    assert low_board["entries"][0]["username"] == "Player_00"
    assert low_board["my_rank"]["rank"] == 12
    assert low_board["my_rank"]["username"] == "Player_11"
    assert low_board["my_rank"]["primary_value"] == 10
    assert "email" not in str(low_board).lower()

    # Client cannot POST a fake score
    assert clients[11].post("/api/leaderboard/quiz", json={"points": 9999}).status_code == 405

    # Deleting Player_00 immediately removes them from the cached leaderboard
    assert (
        clients[0].post("/api/account/delete", json={"current_password": "BoardPassword!123"}).status_code
        == 200
    )
    updated_board = clients[11].get("/api/leaderboard/quiz").json()
    assert all(e["username"] != "Player_00" for e in updated_board["entries"])
    assert updated_board["entries"][0]["username"] == "Player_01"
    assert updated_board["my_rank"]["rank"] == 11


def test_proxied_terminal_result_automatically_records_leaderboard(make_client) -> None:
    stub = FastAPI()

    @stub.post("/games/{game_id}/confirm")
    def confirm_stub(game_id: str, _player_id: str = Depends(from_gateway)):
        return {
            "id": game_id,
            "status": "won",
            "terminal_result": {
                "game": "mystery",
                "game_ref": game_id,
                "outcome": "won",
                "points": 1,
                "effort": 3,
            },
        }

    client = make_client(proxy_transport=httpx.ASGITransport(app=stub))
    _register_user(client, "autowrite@example.com", "AutoWriter")

    resp = client.post("/api/games/mystery/games/mys_auto_1/confirm", json={"confirmed": True})
    assert resp.status_code == 200

    board = client.get("/api/leaderboard/mystery").json()
    assert board["entries"][0]["username"] == "AutoWriter"
    assert board["entries"][0]["primary_value"] == 1
    assert board["entries"][0]["secondary_value"] == 3
