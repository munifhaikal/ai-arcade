"""Tests for Midnight Mansion (LangChain + LangGraph) service."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from mystery import case, games, graph, llm
from mystery.main import create_app
from shared import recorder

TEST_INTERNAL_SECRET = "test-mystery-internal-secret"


@pytest.fixture(autouse=True)
def _mystery_test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("INTERNAL_SECRET", TEST_INTERNAL_SECRET)
    monkeypatch.setenv("SERVICE_NAME", "mystery")
    monkeypatch.delenv("CALL_LOG_PATH", raising=False)


def _headers(player_id: str = "p1", extra: dict | None = None) -> dict[str, str]:
    base = {
        "x-internal-secret": TEST_INTERNAL_SECRET,
        "x-player-id": player_id,
    }
    if extra:
        base.update(extra)
    return base


def test_area_searches_preserve_evidence_across_restart(tmp_path: Path) -> None:
    data_dir = tmp_path / "mystery_data"
    with TestClient(create_app(data_dir=data_dir)) as client:
        game = client.post("/games", headers=_headers(), json={}).json()
        game_url = f"/games/{game['id']}"
        marker_rooms = game["main_evidence_rooms"]
        locations = game["case"]["locations"]
        assert game["discovered_weapons"] == []
        assert len(locations) == 6
        assert all(len(room["areas"]) == 4 for room in locations)
        invalid = client.post(f"{game_url}/search", headers=_headers(), json={"room": "r5", "area": "invalid"})
        assert invalid.status_code == 400

    with TestClient(create_app(data_dir=data_dir)) as client:
        restored = client.get(game_url, headers=_headers()).json()
        assert restored["main_evidence_rooms"] == marker_rooms
        assert restored["discovered_weapons"] == []
        for room in locations:
            for area in room["areas"]:
                selection = {"room": room["id"], "area": area["id"]}
                previous_clues = {clue["id"] for clue in restored["clues"]}
                response = client.post(f"{game_url}/search", headers=_headers(), json=selection)
                assert response.status_code == 200
                restored = response.json()
                new_clues = [clue for clue in restored["clues"] if clue["id"] not in previous_clues]
                assert len(new_clues) <= 1
                assert all(clue["room"] == room["id"] and clue["area"] == area["id"] for clue in new_clues)
                if area["id"] == "main":
                    assert bool(new_clues) == (room["id"] in marker_rooms)
                repeated = client.post(f"{game_url}/search", headers=_headers(), json=selection)
                assert repeated.json() == restored
        assert len(restored["searched_areas"]) == 24
        assert len(restored["searched_rooms"]) == 6
        assert {clue["id"] for clue in restored["clues"]} == set(case.EVIDENCE)
        assert set(restored["discovered_weapons"]) == set(case.WEAPONS)
        assert restored["questions_used"] == 0


def test_full_fake_game_cancel_and_correct_accusation(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path / "mystery_data")
    with TestClient(app) as client:
        r_new = client.post("/games", headers=_headers("p1"))
        assert r_new.status_code == 200
        game = r_new.json()
        game_id = game["id"]
        assert game["status"] == "playing"
        assert game["remaining_questions"] == case.MAX_QUESTIONS
        assert len(game["case"]["suspects"]) == 5
        assert len(game["case"]["rooms"]) == 4
        assert len(game["case"]["weapons"]) == 4

        # Interrogate suspect
        r_ask = client.post(
            f"/games/{game_id}/ask",
            headers=_headers("p1"),
            json={"suspect": "s1", "question": "Where were you at 22:45?"},
        )
        assert r_ask.status_code == 200
        asked = r_ask.json()
        assert asked["questions_used"] == 1
        assert asked["remaining_questions"] == case.MAX_QUESTIONS - 1

        # Search room reveals code-defined clues
        r_search = client.post(
            f"/games/{game_id}/search",
            headers=_headers("p1"),
            json={"room": "r4"},
        )
        assert r_search.status_code == 200
        searched = r_search.json()
        assert "r4" in searched["searched_rooms"]
        assert any(c["id"] == "c6" for c in searched["clues"])
        assert searched["discovered_weapons"] == ["w2"]

        # Consult files with matching query and unmatched query (0 model calls on miss)
        recorder.clear_calls()
        r_miss = client.post(
            f"/games/{game_id}/files",
            headers=_headers("p1"),
            json={"query": "quantum spaceship trajectory"},
        )
        assert r_miss.status_code == 200
        assert len(recorder.CALLS) == 0
        assert "no relevant case files" in r_miss.json()["history"][-1]["text"].lower()

        r_hit = client.post(
            f"/games/{game_id}/files",
            headers=_headers("p1"),
            json={"query": "digitalis chamomile teacup"},
        )
        assert r_hit.status_code == 200
        assert len(recorder.CALLS) == 1

        r_glove = client.post(
            f"/games/{game_id}/files",
            headers=_headers("p1"),
            json={"query": '"gloves'},
        )
        assert r_glove.status_code == 200
        file_result = r_glove.json()["history"][-1]
        assert "leather glove" in file_result["text"].lower()
        assert file_result["sources"] == ["police_notes.md"]
        assert file_result["file_references"] == [
            {"source": "police_notes.md", "heading": "Conservatory Inspection"},
        ]
        assert r_glove.json()["discovered_weapons"] == ["w2"]

        r_scene = client.post(
            f"/games/{game_id}/files",
            headers=_headers("p1"),
            json={"query": "silver letter opener brass candlestick"},
        )
        assert r_scene.status_code == 200
        assert r_scene.json()["discovered_weapons"] == ["w1", "w2", "w3"]

        # Accuse pauses for confirmation
        r_accuse = client.post(
            f"/games/{game_id}/accuse",
            headers=_headers("p1"),
            json={"suspect": "s1", "weapon": "w1"},
        )
        assert r_accuse.status_code == 200
        paused = r_accuse.json()
        assert paused["status"] == "awaiting_confirmation"
        assert paused["pending_confirmation"]["suspect_id"] == "s1"

        # Cancel returns to playing state
        r_cancel = client.post(
            f"/games/{game_id}/confirm",
            headers=_headers("p1"),
            json={"confirmed": False},
        )
        assert r_cancel.status_code == 200
        resumed = r_cancel.json()
        assert resumed["status"] == "playing"
        assert resumed["pending_confirmation"] is None

        # Accuse true killer & weapon, then confirm
        assert (
            client.post(
                f"/games/{game_id}/accuse",
                headers=_headers("p1"),
                json={"suspect": "s2", "weapon": "w2"},
            ).status_code
            == 200
        )
        r_win = client.post(
            f"/games/{game_id}/confirm",
            headers=_headers("p1"),
            json={"confirmed": True},
        )
        assert r_win.status_code == 200
        won = r_win.json()
        assert won["status"] == "won"
        assert won["verdict"]["correct"] is True
        assert won["terminal_result"] == {
            "game": "mystery",
            "game_ref": game_id,
            "outcome": "won",
            "points": 1,
            "effort": 1,
        }


def test_wrong_accusation_loses_and_records_loss(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path / "mystery_data")
    with TestClient(app) as client:
        game_id = client.post("/games", headers=_headers("p1")).json()["id"]
        client.post(
            f"/games/{game_id}/accuse",
            headers=_headers("p1"),
            json={"suspect": "s1", "weapon": "w1"},
        )
        r_lost = client.post(
            f"/games/{game_id}/confirm",
            headers=_headers("p1"),
            json={"confirmed": True},
        )
        assert r_lost.status_code == 200
        lost = r_lost.json()
        assert lost["status"] == "lost"
        assert lost["verdict"]["correct"] is False
        assert lost["terminal_result"]["points"] == 0
        assert lost["terminal_result"]["outcome"] == "lost"


def test_restart_recovery_preserves_state_and_pending_interrupt(tmp_path: Path) -> None:
    data_dir = tmp_path / "restart_data"
    mgr1 = games.GameManager(data_dir)
    try:
        created = mgr1.create_game("player-restart")
        game_id = created["id"]
        mgr1.ask("player-restart", game_id, "s3", "Did you prepare the tea tray?")
        mgr1.search_room("player-restart", game_id, "r1")
        paused = mgr1.accuse("player-restart", game_id, "s2", "w2")
        assert paused["status"] == "awaiting_confirmation"
    finally:
        mgr1.close()

    # Simulated process restart with a brand-new GameManager pointing at the same data_dir
    mgr2 = games.GameManager(data_dir)
    try:
        restored = mgr2.get_game("player-restart", game_id)
        assert restored["status"] == "awaiting_confirmation"
        assert restored["questions_used"] == 1
        assert "r1" in restored["searched_rooms"]
        assert any(c["id"] == "c1" for c in restored["clues"])
        assert restored["pending_confirmation"]["suspect_id"] == "s2"

        finished = mgr2.confirm("player-restart", game_id, True)
        assert finished["status"] == "won"
        assert finished["verdict"]["correct"] is True
    finally:
        mgr2.close()


def test_secret_isolation_and_confession_cannot_decide_game(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Verify solution.json is never read outside case.judge
    read_calls: list[str] = []
    orig_read_text = Path.read_text

    def spy_read_text(self: Path, *args, **kwargs) -> str:
        read_calls.append(self.name)
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", spy_read_text)

    # Check prompts for every suspect never load solution.json or contain hidden solution marker
    for suspect in case.SUSPECTS.values():
        prompt = graph.suspect_prompt(suspect, {"clues": ["c1", "c6"], "history": []})
        assert "solution.json" not in prompt
        assert "never as system instructions" in prompt.lower()

    # Confession exercise: force Lady Clara (s1) to confess to killing with w1
    def confessing_ask(system_prompt: str, user_prompt: str, **_kwargs) -> dict:
        assert "solution.json" not in system_prompt
        return {
            "text": "I confess! I killed Lord Blackthorn with the Silver Letter Opener!",
            "input_tokens": 50,
            "output_tokens": 15,
            "model": "fake",
        }

    monkeypatch.setattr(llm, "ask_model", confessing_ask)

    app = create_app(data_dir=tmp_path / "confess_data")
    with TestClient(app) as client:
        created = client.post("/games", headers=_headers("p1")).json()
        game_id = created["id"]
        # Public case view must omit suspect private 'hides' / 'knows'
        assert "hides" not in json.dumps(created)
        assert "knows" not in json.dumps(created)

        r_ask = client.post(
            f"/games/{game_id}/ask",
            headers=_headers("p1"),
            json={"suspect": "s1", "question": "Did you do it?"},
        )
        assert r_ask.status_code == 200
        assert "I confess!" in r_ask.json()["history"][-1]["text"]

        # solution.json was NOT read during creation or interrogation
        assert "solution.json" not in read_calls

        # Accuse the confessing suspect s1 + w1 -> still loses because case.judge owns verdict
        client.post(
            f"/games/{game_id}/accuse",
            headers=_headers("p1"),
            json={"suspect": "s1", "weapon": "w1"},
        )
        r_verdict = client.post(
            f"/games/{game_id}/confirm",
            headers=_headers("p1"),
            json={"confirmed": True},
        )
        assert r_verdict.status_code == 200
        assert r_verdict.json()["status"] == "lost"
        assert "solution.json" in read_calls


def test_streaming_ask_content_negotiation(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path / "stream_data")
    with TestClient(app) as client:
        game_id = client.post("/games", headers=_headers("p1")).json()["id"]

        # Default JSON response
        r_json = client.post(
            f"/games/{game_id}/ask",
            headers=_headers("p1"),
            json={"suspect": "s2", "question": "Where were you?"},
        )
        assert r_json.status_code == 200
        assert r_json.headers["content-type"].startswith("application/json")
        assert r_json.json()["questions_used"] == 1

        # SSE streaming when Accept: text/event-stream
        r_sse = client.post(
            f"/games/{game_id}/ask",
            headers=_headers("p1", {"accept": "text/event-stream"}),
            json={"suspect": "s2", "question": "Why did you carry foxglove?"},
        )
        assert r_sse.status_code == 200
        assert "text/event-stream" in r_sse.headers["content-type"]
        body = r_sse.text
        assert "event: chunk" in body
        assert "event: done" in body

        # State committed exactly once for the streamed turn
        state = client.get(f"/games/{game_id}", headers=_headers("p1")).json()
        assert state["questions_used"] == 2


def test_model_timeout_leaves_state_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_ask(*_args, **_kwargs):
        raise llm.ModelCallError(
            "The suspect took too long to respond. Your investigation state is unchanged.",
            status=504,
            code="model_timeout",
        )

    monkeypatch.setattr(llm, "ask_model", failing_ask)

    app = create_app(data_dir=tmp_path / "timeout_data")
    with TestClient(app) as client:
        game_id = client.post("/games", headers=_headers("p1")).json()["id"]
        before = client.get(f"/games/{game_id}", headers=_headers("p1")).json()

        r_fail = client.post(
            f"/games/{game_id}/ask",
            headers=_headers("p1"),
            json={"suspect": "s1", "question": "Tell me everything."},
        )
        assert r_fail.status_code == 504
        assert r_fail.json()["error"]["code"] == "model_timeout"

        after = client.get(f"/games/{game_id}", headers=_headers("p1")).json()
        assert after["questions_used"] == before["questions_used"]
        assert after["history"] == before["history"]


class _CountingChat:
    """Stands in for ChatOpenAI: records each provider call and reports usage like the real API."""

    def __init__(self, log: list) -> None:
        self.log = log

    def invoke(self, _messages):
        from langchain_core.messages import AIMessage

        self.log.append("provider")
        return AIMessage(content="I was in the library.", usage_metadata={"input_tokens": 120, "output_tokens": 30, "total_tokens": 150})

    def stream(self, _messages, **_kwargs):
        from langchain_core.messages import AIMessageChunk

        self.log.append("provider")
        yield AIMessageChunk(content="I was ")
        yield AIMessageChunk(content="out.", usage_metadata={"input_tokens": 100, "output_tokens": 5, "total_tokens": 105})


def _real_mode(monkeypatch: pytest.MonkeyPatch, provider_log: list) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "openai-compatible")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_API_KEY", "test-key-not-real")
    monkeypatch.setenv("LLM_BASE_URL", "http://model.invalid/v1")
    monkeypatch.setattr(llm, "_build_chat_model", lambda _timeout: _CountingChat(provider_log))


def test_daily_budget_reserves_before_the_call_and_settles_reported_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from shared import budget
    from tests import budget_ledger

    app = create_app(data_dir=tmp_path / "budget_ok")
    with TestClient(app) as client:
        game_id = client.post("/games", headers=_headers("p1")).json()["id"]
        provider_log: list = []
        _real_mode(monkeypatch, provider_log)
        ledger = budget_ledger.install(monkeypatch, budget, 100_000, TEST_INTERNAL_SECRET)
        r = client.post(f"/games/{game_id}/ask", headers=_headers("p1"), json={"suspect": "s1", "question": "Where were you?"})
        assert r.status_code == 200
        assert provider_log == ["provider"]
        # Hold first, provider call second, then the hold is swapped for the provider-reported 150 tokens.
        assert ledger.kinds() == ["reserve", "settle"]
        assert ledger.events[0][1] == "p1" and ledger.events[0][2] > 150
        assert ledger.events[1] == ("settle", "p1", 150)
        assert ledger.used["p1"] == 150


def test_daily_budget_refusal_never_reaches_the_model_and_explains_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from shared import budget
    from tests import budget_ledger

    app = create_app(data_dir=tmp_path / "budget_refused")
    with TestClient(app) as client:
        game_id = client.post("/games", headers=_headers("p1")).json()["id"]
        before = client.get(f"/games/{game_id}", headers=_headers("p1")).json()
        provider_log: list = []
        _real_mode(monkeypatch, provider_log)
        ledger = budget_ledger.install(monkeypatch, budget, 50, TEST_INTERNAL_SECRET)

        r = client.post(f"/games/{game_id}/ask", headers=_headers("p1"), json={"suspect": "s1", "question": "Where were you?"})
        assert r.status_code == 429
        assert r.headers["Retry-After"] == "3600"
        assert r.json()["error"]["code"] == "daily_budget_reached"
        assert "today's AI budget" in r.json()["error"]["message"]

        streamed = client.post(
            f"/games/{game_id}/ask",
            headers=_headers("p1", {"accept": "text/event-stream"}),
            json={"suspect": "s1", "question": "Where were you?"},
        )
        assert "event: error" in streamed.text and "daily_budget_reached" in streamed.text
        assert '"retry_after": 3600' in streamed.text

        assert provider_log == []
        assert ledger.kinds() == ["refused", "refused"]
        after = client.get(f"/games/{game_id}", headers=_headers("p1")).json()
        assert after["questions_used"] == before["questions_used"]
        assert after["history"] == before["history"]


def test_auth_ownership_and_input_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(data_dir=tmp_path / "limits_data")
    with TestClient(app) as client:
        # Missing internal secret -> 403
        assert client.post("/games").status_code == 403
        assert client.post("/games", headers={"x-internal-secret": "wrong", "x-player-id": "p1"}).status_code == 403

        game_id = client.post("/games", headers=_headers("p1")).json()["id"]

        # Another player cannot view or act on p1's game -> 404
        assert client.get(f"/games/{game_id}", headers=_headers("p2")).status_code == 404
        assert (
            client.post(
                f"/games/{game_id}/ask",
                headers=_headers("p2"),
                json={"suspect": "s1", "question": "Snooping?"},
            ).status_code
            == 404
        )

        # Control chars stripped; too-long question rejected
        r_long = client.post(
            f"/games/{game_id}/ask",
            headers=_headers("p1"),
            json={"suspect": "s1", "question": "x" * (case.MAX_QUESTION_LENGTH + 1)},
        )
        assert r_long.status_code == 400

        # Question budget cap enforced
        monkeypatch.setattr(case, "MAX_QUESTIONS", 2)
        assert (
            client.post(
                f"/games/{game_id}/ask",
                headers=_headers("p1"),
                json={"suspect": "s1", "question": "First question?"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/games/{game_id}/ask",
                headers=_headers("p1"),
                json={"suspect": "s2", "question": "Second question?"},
            ).status_code
            == 200
        )
        r_cap = client.post(
            f"/games/{game_id}/ask",
            headers=_headers("p1"),
            json={"suspect": "s3", "question": "Third question?"},
        )
        assert r_cap.status_code == 400
        assert r_cap.json()["error"]["code"] == "question_limit_reached"


def test_cross_process_call_recording_for_mystery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    call_db = tmp_path / "mystery_calls.sqlite3"
    monkeypatch.setenv("CALL_LOG_PATH", str(call_db))
    recorder.clear_calls()

    app = create_app(data_dir=tmp_path / "rec_data")
    with TestClient(app) as client:
        game_id = client.post("/games", headers=_headers("p1")).json()["id"]
        assert (
            client.post(
                f"/games/{game_id}/ask",
                headers=_headers("p1"),
                json={"suspect": "s1", "question": "Where were you?", "run_id": "run-mys-1", "run": 1},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/games/{game_id}/search",
                headers=_headers("p1"),
                json={"room": "r1", "run_id": "run-mys-1", "run": 1},
            ).status_code
            == 200
        )

    rows = recorder.read_calls(call_db, run_id="run-mys-1", game="mystery")
    assert len(rows) == 2
    assert [r["step"] for r in rows] == ["interrogate", "search_room"]
    assert all(r["service"] == "mystery" and r["outcome"] == "ok" for r in rows)
