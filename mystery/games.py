"""Persistent SQLite-checkpointed game manager for Midnight Mansion."""

from __future__ import annotations

import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from mystery import case, graph, llm, rules


class GameManager:
    """Manages owned Midnight Mansion games backed by LangGraph SqliteSaver."""

    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

        self._meta_conn = sqlite3.connect(
            self.data_dir / "mystery_games.sqlite3",
            timeout=5.0,
            check_same_thread=False,
        )
        self._meta_conn.row_factory = sqlite3.Row
        self._meta_conn.execute("PRAGMA journal_mode=WAL;")
        self._meta_conn.execute("PRAGMA busy_timeout=5000;")
        self._meta_conn.execute(
            """
            CREATE TABLE IF NOT EXISTS mystery_games (
                game_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                thread_id TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            )
            """
        )
        self._meta_conn.commit()

        self._ckpt_conn = sqlite3.connect(
            self.data_dir / "mystery_checkpoints.sqlite3",
            timeout=5.0,
            check_same_thread=False,
        )
        self._ckpt_conn.execute("PRAGMA journal_mode=WAL;")
        self._ckpt_conn.execute("PRAGMA busy_timeout=5000;")
        self.checkpointer = SqliteSaver(self._ckpt_conn)
        self.checkpointer.setup()
        self.graph = graph.build_graph(self.checkpointer)

    def close(self) -> None:
        """Close underlying SQLite connections cleanly."""
        with self._lock:
            self._meta_conn.close()
            self._ckpt_conn.close()

    def _config(self, thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}}

    def _require_owned_thread(self, owner_id: str, game_id: str) -> str:
        row = self._meta_conn.execute(
            "SELECT owner_id, thread_id FROM mystery_games WHERE game_id = ?",
            (game_id,),
        ).fetchone()
        if row is None or str(row["owner_id"]) != str(owner_id):
            raise rules.BadAction("Game not found.", status=404, code="game_not_found")
        return str(row["thread_id"])

    def _read_snapshot(self, thread_id: str) -> tuple[dict, dict | None]:
        snap = self.graph.get_state(self._config(thread_id))
        values = dict(snap.values or {})
        pending: dict | None = None
        for task in getattr(snap, "tasks", ()) or ():
            interrupts = getattr(task, "interrupts", ()) or ()
            if interrupts:
                val = getattr(interrupts[0], "value", None)
                if isinstance(val, dict):
                    pending = dict(val)
                else:
                    pending = {"prompt": str(val)}
                break
        return values, pending

    def _public_view(self, game_id: str, values: dict, pending: dict | None) -> dict:
        status = "awaiting_confirmation" if pending is not None else values.get("status", "playing")
        questions_used = int(values.get("questions_used", 0))
        clue_ids = list(values.get("clues", []))
        history = list(values.get("history", []))
        placements = values.get("placements") or case.place_clues(game_id)
        found_at = values.get("found_at", {})
        clue_items = [
            {"id": cid, "text": case.EVIDENCE[cid], "room": case.CLUE_ROOMS[cid], "area": found_at.get(cid)}
            for cid in clue_ids if cid in case.EVIDENCE
        ]
        verdict = values.get("verdict")
        terminal_result = None
        if status in ("won", "lost"):
            terminal_result = {
                "game": "mystery",
                "game_ref": game_id,
                "outcome": status,
                "points": 1 if status == "won" else 0,
                "effort": questions_used,
            }

        return {
            "id": game_id,
            "status": status,
            "questions_used": questions_used,
            "max_questions": case.MAX_QUESTIONS,
            "remaining_questions": max(0, case.MAX_QUESTIONS - questions_used),
            "clues": clue_items,
            "discovered_weapons": case.discovered_weapons(clue_ids, history),
            "searched_rooms": list(values.get("searched", [])),
            "searched_areas": list(values.get("searched_areas", [])),
            "main_evidence_rooms": [
                case.CLUE_ROOMS[cid]
                for cid, area in placements.items() if area == "main" and cid not in clue_ids
            ],
            "history": history,
            "pending_confirmation": pending,
            "verdict": verdict,
            "terminal_result": terminal_result,
            "case": case.public_case_view(),
        }

    def _ensure_playable(self, values: dict, pending: dict | None) -> None:
        if pending is not None:
            raise rules.BadAction(
                "Please confirm or cancel your pending accusation first.",
                status=409,
                code="pending_confirmation",
            )
        if values.get("status") in ("won", "lost"):
            raise rules.BadAction(
                "This case is already finished.",
                status=409,
                code="game_finished",
            )

    def create_game(self, owner_id: str) -> dict:
        """Create and checkpoint a new Midnight Mansion investigation for owner_id."""
        game_id = f"mys_{uuid.uuid4().hex[:12]}"
        thread_id = f"thr_{uuid.uuid4().hex}"
        created_at = datetime.now(timezone.utc).isoformat()
        initial_state: graph.GameState = {
            "history": [
                graph.say(
                    "narrator",
                    f"Welcome to {case.PUBLIC['title']}. Question suspects, inspect rooms, or consult the case files.",
                )
            ],
            "clues": [],
            "searched": [],
            "placements": case.place_clues(game_id),
            "questions_used": 0,
            "tokens_used": 0,
            "status": "playing",
            "pending_accusation": None,
            "verdict": None,
        }
        with self._lock:
            self._meta_conn.execute(
                "INSERT INTO mystery_games (game_id, owner_id, thread_id, created_at) VALUES (?, ?, ?, ?)",
                (game_id, str(owner_id), thread_id, created_at),
            )
            self._meta_conn.commit()
            self.graph.update_state(
                self._config(thread_id),
                initial_state,
                as_node="interrogate",
            )
            values, pending = self._read_snapshot(thread_id)
            return self._public_view(game_id, values, pending)

    def get_game(self, owner_id: str, game_id: str) -> dict:
        """Return the current checkpointed state of an owned game."""
        with self._lock:
            thread_id = self._require_owned_thread(owner_id, game_id)
            values, pending = self._read_snapshot(thread_id)
            return self._public_view(game_id, values, pending)

    def ask(
        self,
        owner_id: str,
        game_id: str,
        suspect_id: str,
        question: str,
        *,
        request_id: str = "",
        run_id: str = "",
        run: int = 0,
    ) -> dict:
        """Interrogate a suspect and return the updated game state."""
        with self._lock:
            thread_id = self._require_owned_thread(owner_id, game_id)
            values, pending = self._read_snapshot(thread_id)
            self._ensure_playable(values, pending)
            rules.validate_suspect(suspect_id)
            cleaned = rules.clean_question(question)
            rules.check_question_budget(int(values.get("questions_used", 0)))
            rules.check_token_budget(int(values.get("tokens_used", 0)))

            self.graph.invoke(
                {
                    "turn": {
                        "action": "ask",
                        "suspect_id": suspect_id,
                        "question": cleaned,
                        "request_id": request_id,
                        "run_id": run_id,
                        "player_id": str(owner_id),
                        "run": run,
                    }
                },
                self._config(thread_id),
            )
            new_values, new_pending = self._read_snapshot(thread_id)
            return self._public_view(game_id, new_values, new_pending)

    def prepare_ask(self, owner_id: str, game_id: str, suspect_id: str, question: str) -> tuple[str, dict, dict, str]:
        """Validate and return (thread_id, suspect, state_values, cleaned_question) for streaming."""
        with self._lock:
            thread_id = self._require_owned_thread(owner_id, game_id)
            values, pending = self._read_snapshot(thread_id)
            self._ensure_playable(values, pending)
            suspect = rules.validate_suspect(suspect_id)
            cleaned = rules.clean_question(question)
            rules.check_question_budget(int(values.get("questions_used", 0)))
            rules.check_token_budget(int(values.get("tokens_used", 0)))
            return thread_id, suspect, values, cleaned

    def stream_ask(
        self,
        owner_id: str,
        game_id: str,
        suspect_id: str,
        question: str,
        *,
        request_id: str = "",
        run_id: str = "",
        run: int = 0,
    ) -> Iterator[tuple[str, dict]]:
        """Validate synchronously, stream reply chunks, then commit state atomically."""
        thread_id, suspect, values, cleaned = self.prepare_ask(
            owner_id, game_id, suspect_id, question
        )
        prompt = graph.suspect_prompt(suspect, values)

        def _generator() -> Iterator[tuple[str, dict]]:
            usage: dict = {}
            try:
                for chunk in llm.stream_model(
                    prompt,
                    cleaned,
                    step="interrogate",
                    run_id=run_id,
                    request_id=request_id,
                    player_id=str(owner_id),
                    run=run,
                    usage_out=usage,
                ):
                    yield ("chunk", {"text": chunk})
            except llm.ModelCallError as exc:
                event = {"code": exc.code, "message": exc.message}
                if exc.retry_after:
                    event["retry_after"] = exc.retry_after
                yield ("error", event)
                return

            total_tokens = int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
            with self._lock:
                self.graph.invoke(
                    {
                        "turn": {
                            "action": "ask",
                            "suspect_id": suspect_id,
                            "question": cleaned,
                            "streamed_reply": usage.get("text", ""),
                            "streamed_tokens": total_tokens,
                            "request_id": request_id,
                            "run_id": run_id,
                            "player_id": str(owner_id),
                            "run": run,
                        }
                    },
                    self._config(thread_id),
                )
                new_values, new_pending = self._read_snapshot(thread_id)
                view = self._public_view(game_id, new_values, new_pending)
            yield ("done", view)

        return _generator()

    def search_room(
        self,
        owner_id: str,
        game_id: str,
        room_id: str,
        *,
        area: str | None = None,
        request_id: str = "",
        run_id: str = "",
        run: int = 0,
    ) -> dict:
        """Search a mansion room for code-defined clues and atmosphere."""
        with self._lock:
            thread_id = self._require_owned_thread(owner_id, game_id)
            values, pending = self._read_snapshot(thread_id)
            self._ensure_playable(values, pending)
            rules.validate_room(room_id)
            if area is not None:
                if area not in case.AREAS[room_id]:
                    raise rules.BadAction("Unknown search area.", status=400, code="unknown_area")
                if room_id in values.get("searched", []) or f"{room_id}:{area}" in values.get("searched_areas", []):
                    return self._public_view(game_id, values, pending)
            else:
                rules.check_token_budget(int(values.get("tokens_used", 0)))
            placements = values.get("placements") or case.place_clues(game_id)

            self.graph.invoke(
                {
                    "turn": {
                        "action": "search",
                        "room_id": room_id,
                        "area": area,
                        "placements": placements,
                        "request_id": request_id,
                        "run_id": run_id,
                        "player_id": str(owner_id),
                        "run": run,
                    }
                },
                self._config(thread_id),
            )
            new_values, new_pending = self._read_snapshot(thread_id)
            return self._public_view(game_id, new_values, new_pending)

    def consult_files(
        self,
        owner_id: str,
        game_id: str,
        query: str,
        *,
        request_id: str = "",
        run_id: str = "",
        run: int = 0,
    ) -> dict:
        """Search public case files and return a grounded summary."""
        with self._lock:
            thread_id = self._require_owned_thread(owner_id, game_id)
            values, pending = self._read_snapshot(thread_id)
            self._ensure_playable(values, pending)
            cleaned = rules.clean_question(query)
            rules.check_token_budget(int(values.get("tokens_used", 0)))

            self.graph.invoke(
                {
                    "turn": {
                        "action": "files",
                        "question": cleaned,
                        "request_id": request_id,
                        "run_id": run_id,
                        "player_id": str(owner_id),
                        "run": run,
                    }
                },
                self._config(thread_id),
            )
            new_values, new_pending = self._read_snapshot(thread_id)
            return self._public_view(game_id, new_values, new_pending)

    def accuse(
        self,
        owner_id: str,
        game_id: str,
        suspect_id: str,
        weapon_id: str,
    ) -> dict:
        """Initiate an accusation and pause at the LangGraph confirmation interrupt."""
        with self._lock:
            thread_id = self._require_owned_thread(owner_id, game_id)
            values, pending = self._read_snapshot(thread_id)
            self._ensure_playable(values, pending)
            rules.validate_suspect(suspect_id)
            rules.validate_weapon(weapon_id)

            self.graph.invoke(
                {
                    "turn": {
                        "action": "accuse",
                        "suspect_id": suspect_id,
                        "weapon_id": weapon_id,
                    }
                },
                self._config(thread_id),
            )
            new_values, new_pending = self._read_snapshot(thread_id)
            return self._public_view(game_id, new_values, new_pending)

    def confirm(self, owner_id: str, game_id: str, confirmed: bool) -> dict:
        """Resume a paused accusation with True (judge) or False (return to case)."""
        with self._lock:
            thread_id = self._require_owned_thread(owner_id, game_id)
            values, pending = self._read_snapshot(thread_id)
            if pending is None:
                raise rules.BadAction(
                    "No accusation is awaiting confirmation.",
                    status=409,
                    code="no_pending_accusation",
                )
            self.graph.invoke(Command(resume=bool(confirmed)), self._config(thread_id))
            new_values, new_pending = self._read_snapshot(thread_id)
            return self._public_view(game_id, new_values, new_pending)
