"""Round-by-round Quiz Showdown engine and owner-scoped manager."""

from __future__ import annotations

import copy
import os
import random
import threading
import time
import uuid
from collections import deque
from typing import Callable, Iterable

from quiz import rules
from quiz.quiz_agents import agent
from shared import logs


class Game:
    """Server-owned Quiz Showdown session with isolated key storage and timing."""

    def __init__(
        self,
        topic: str | None,
        players: Iterable[str],
        *,
        game_id: str | None = None,
        owner_id: str = "player",
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.id = game_id or f"quz_{uuid.uuid4().hex[:12]}"
        self.owner_id = str(owner_id)
        self.topic = rules.clean_topic(topic)
        self.players = list(players)
        self.scores: dict[str, int] = {p: 0 for p in self.players}
        self._clock = clock

        self.round_number = 0
        self.status = "playing"
        self._answer_key: int | None = None
        self._current_question: dict | None = None
        self._asked_at: float | None = None
        self._deadline: float | None = None
        self._round_open = False
        self._player_choice: int | None = None
        self._player_late = False
        self._last_round_result: dict | None = None
        self.history: list[dict] = []
        self.terminal_result: dict | None = None
        rng = random.Random(self.id)
        rounds = range(1, rules.ROUNDS + 1)
        self._risky_rounds = {
            "rookie": set(rng.sample(rounds, 2)),
            "joker": {rng.choice(rounds)},
        }

    def next_round(
        self,
        *,
        recent_questions: tuple[str, ...] = (),
        run_id: str = "",
        request_id: str = "",
        run: int = 0,
    ) -> dict:
        """Generate the next round question, shuffle options, and store the key privately."""
        if self.status == "finished":
            raise rules.BadMove("This quiz game is already finished.", status=409, code="game_finished")
        if self._round_open:
            raise rules.BadMove(
                "Submit an answer for the current round before advancing.",
                status=409,
                code="round_still_open",
            )
        if self.round_number >= rules.ROUNDS:
            raise rules.BadMove("Maximum rounds reached.", status=409, code="max_rounds_reached")

        next_num = self.round_number + 1
        avoid_questions = tuple(dict.fromkeys((*recent_questions, *(entry["question"] for entry in self.history))))
        raw_q = agent.generate_question(
            self.topic,
            next_num,
            avoid_questions=avoid_questions,
            practice_seed=self.id,
            run_id=run_id,
            request_id=request_id,
            player_id=self.owner_id,
            run=run,
        )
        shuffled_q = rules.shuffled(raw_q)

        self.round_number = next_num
        self._answer_key = int(shuffled_q.correct)
        self._current_question = {
            "round": self.round_number,
            "question": shuffled_q.question,
            "options": list(shuffled_q.options),
        }
        now_ts = float(self._clock())
        self._asked_at = now_ts
        self._deadline = now_ts + rules.ANSWER_SECONDS
        self._round_open = True
        self._player_choice = None
        self._player_late = False
        return self.view()

    def answer(
        self,
        player: str,
        choice: int,
        *,
        round_number: int | None = None,
        run_id: str = "",
        request_id: str = "",
        run: int = 0,
    ) -> dict:
        """Validate timing, round number, and uniqueness, then score the round."""
        if self.status == "finished":
            raise rules.BadMove("This quiz game is already finished.", status=409, code="game_finished")
        if round_number is not None and int(round_number) != self.round_number:
            raise rules.BadMove(
                "That answer belongs to a different round.",
                status=409,
                code="stale_round",
            )
        if not self._round_open or self._asked_at is None or self._answer_key is None:
            raise rules.BadMove(
                "This round has already been answered. Advance to the next round.",
                status=409,
                code="duplicate_answer",
            )
        if isinstance(choice, bool) or not isinstance(choice, int) or choice < 0 or choice > 3:
            raise rules.BadMove("Choice must be an integer from 0 to 3.", status=400, code="invalid_choice")

        on_time = rules.in_time(self._asked_at, float(self._clock()))
        self._player_choice = choice if on_time else None
        self._player_late = not on_time
        return self.finish_round(player=player, run_id=run_id, request_id=request_id, run=run)

    def finish_round(
        self,
        *,
        player: str = "player",
        run_id: str = "",
        request_id: str = "",
        run: int = 0,
    ) -> dict:
        """Run the isolated parallel panel and score all picks in Python."""
        if not self._round_open or self._current_question is None or self._answer_key is None:
            raise rules.BadMove("No active round to finish.", status=409, code="no_open_round")

        public_payload = {
            "round": self.round_number,
            "question": self._current_question["question"],
            "options": list(self._current_question["options"]),
        }
        panel_out = agent.run_panel(
            public_payload,
            run_id=run_id,
            request_id=request_id,
            player_id=self.owner_id,
            run=run,
        )

        correct_key = self._answer_key
        choices: dict[str, int | None] = {player: self._player_choice}
        contestants_summary: dict[str, dict] = {}
        for cname in agent.CONTESTANTS:
            answer = panel_out[cname]
            pick = int(answer["choice"])
            reason = answer["reason"]
            if self.round_number in self._risky_rounds.get(cname, ()):
                backup = answer.get("backup_choice")
                if backup is not None and backup != pick and answer.get("backup_reason"):
                    pick, reason = backup, answer["backup_reason"]
                else:
                    pick = (pick + 1) % len(public_payload["options"])
                    reason = {
                        "rookie": "I hesitated and hit the next buzzer. Going with it!",
                        "joker": "My sensible guess can wait. I’m taking a chance on this one!",
                    }[cname]
            choices[cname] = pick
            contestants_summary[cname] = {
                "choice": pick,
                "reason": reason,
                "correct": pick == correct_key,
            }

        self.scores = rules.score(self.scores, correct_key, choices)

        round_summary = {
            "round": self.round_number,
            "question": public_payload["question"],
            "options": public_payload["options"],
            "correct": correct_key,
            "player_choice": self._player_choice,
            "player_late": self._player_late,
            "player_correct": (self._player_choice == correct_key),
            "fact_checker": panel_out["fact_checker"],
            "host": panel_out["host"],
            "contestants": contestants_summary,
            "scores": dict(self.scores),
        }
        self.history.append(round_summary)
        self._last_round_result = round_summary
        self._round_open = False
        self._answer_key = None
        self._current_question = None

        if self.round_number >= rules.ROUNDS:
            self.status = "finished"
            self.terminal_result = {
                "game": "quiz",
                "game_ref": self.id,
                "outcome": "finished",
                "points": int(self.scores.get(player, 0)),
                "effort": 1,
            }

        if os.environ.get("ARCADE_SILENCE_LOGS", "").strip() != "1":
            logs.log_event(
                "round_scored",
                level="INFO",
                service="quiz",
                request_id=request_id,
                player_id=self.owner_id,
                game="quiz",
                game_id=self.id,
                step=f"round_{self.round_number}",
                outcome="late" if self._player_late else "ok",
                player_correct=bool(round_summary["player_correct"]),
                finished=(self.status == "finished"),
            )

        return self.view()

    def view(self) -> dict:
        """Return a browser-safe snapshot (never exposing the open round's key)."""
        now_ts = float(self._clock())
        secs_left = (
            max(0, int(round(self._deadline - now_ts)))
            if self._round_open and self._deadline is not None
            else 0
        )
        return {
            "id": self.id,
            "topic": self.topic,
            "status": self.status,
            "round_number": self.round_number,
            "total_rounds": rules.ROUNDS,
            "round_open": self._round_open,
            "question": self._current_question["question"] if self._round_open and self._current_question else None,
            "options": list(self._current_question["options"]) if self._round_open and self._current_question else None,
            "deadline": self._deadline if self._round_open else None,
            "seconds_remaining": secs_left,
            "scores": dict(self.scores),
            "last_round": copy.deepcopy(self._last_round_result),
            "history": copy.deepcopy(self.history),
            "terminal_result": copy.deepcopy(self.terminal_result),
        }


class QuizManager:
    """Thread-safe owner-scoped manager for Quiz Showdown sessions."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._games: dict[str, Game] = {}
        self._game_locks: dict[str, threading.Lock] = {}
        self._question_locks: dict[str, threading.Lock] = {}
        self._recent_questions: dict[str, deque[str]] = {}

    def _open_round(self, game: Game, *, run_id: str, request_id: str, run: int) -> dict:
        """Reserve fresh questions across a player's matches, including concurrent requests."""
        with self._lock:
            lock = self._question_locks.setdefault(game.owner_id, threading.Lock())
            recent = self._recent_questions.setdefault(game.owner_id, deque(maxlen=rules.RECENT_QUESTION_LIMIT))
        with lock:
            state = game.next_round(
                recent_questions=tuple(recent),
                run_id=run_id,
                request_id=request_id,
                run=run,
            )
            recent.append(state["question"])
            return state

    def _get_owned(self, owner_id: str, game_id: str) -> tuple[Game, threading.Lock]:
        with self._lock:
            game = self._games.get(game_id)
            lock = self._game_locks.get(game_id)
        if game is None or lock is None or game.owner_id != str(owner_id):
            raise rules.BadMove("Quiz game not found.", status=404, code="game_not_found")
        return game, lock

    def create_game(
        self,
        owner_id: str,
        topic: str | None = None,
        *,
        request_id: str = "",
        run_id: str = "",
        run: int = 0,
    ) -> dict:
        """Create an owned quiz game and start Round 1 immediately."""
        players = ["player", *agent.CONTESTANTS.keys()]
        game = Game(topic, players, owner_id=owner_id, clock=self._clock)
        state = self._open_round(game, run_id=run_id, request_id=request_id, run=run)
        with self._lock:
            self._games[game.id] = game
            self._game_locks[game.id] = threading.Lock()
        return state

    def get_game(self, owner_id: str, game_id: str) -> dict:
        game, lock = self._get_owned(owner_id, game_id)
        with lock:
            return game.view()

    def answer(
        self,
        owner_id: str,
        game_id: str,
        choice: int,
        *,
        round_number: int | None = None,
        request_id: str = "",
        run_id: str = "",
        run: int = 0,
    ) -> dict:
        game, lock = self._get_owned(owner_id, game_id)
        with lock:
            return game.answer(
                "player",
                choice,
                round_number=round_number,
                run_id=run_id,
                request_id=request_id,
                run=run,
            )

    def next_round(
        self,
        owner_id: str,
        game_id: str,
        *,
        request_id: str = "",
        run_id: str = "",
        run: int = 0,
    ) -> dict:
        game, lock = self._get_owned(owner_id, game_id)
        with lock:
            return self._open_round(game, run_id=run_id, request_id=request_id, run=run)
