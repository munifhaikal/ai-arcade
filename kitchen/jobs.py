"""Background cooking job manager with atomic per-player concurrency locking."""

from __future__ import annotations

import copy
import os
import threading
import uuid
from contextvars import copy_context
from typing import Iterable

from kitchen import flow, llm, rules
from shared import logs


class JobManager:
    """Thread-safe manager allowing one active Fridge Wars cooking job per player."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._orders: dict[str, dict] = {}
        self._active_by_player: dict[str, str] = {}

    def _public_snapshot(self, order: dict) -> dict:
        status = order["status"]
        attempt = int(order["attempt"])
        return {
            "id": order["id"],
            "status": status,
            "stage": order.get("stage", status),
            "attempt": attempt,
            "max_attempts": rules.MAX_ATTEMPTS,
            "redos": max(0, attempt - 1),
            "progress": list(order["progress"]),
            "usable": list(order["usable"]),
            "rejected": list(order["rejected"]),
            "served": copy.deepcopy(order["served"]) if status == "served" else None,
            "reason": order["reason"],
            "error": copy.deepcopy(order["error"]),
            "terminal_result": copy.deepcopy(order["terminal_result"]),
            "rounds": copy.deepcopy(order["rounds"]),
        }

    def create_order(self, owner_id: str) -> dict:
        """Create a draft Fridge Wars order owned by owner_id."""
        order_id = f"kit_{uuid.uuid4().hex[:12]}"
        order = {
            "id": order_id,
            "owner_id": str(owner_id),
            "status": "draft",
            "attempt": 0,
            "progress": ["Draft order created. Submit ingredients and allergies to start cooking."],
            "usable": [],
            "rejected": [],
            "served": None,
            "reason": "",
            "error": None,
            "terminal_result": None,
            "rounds": [],
        }
        with self._lock:
            self._orders[order_id] = order
            return self._public_snapshot(order)

    def get_order(self, owner_id: str, order_id: str) -> dict:
        """Return the current status and permitted result of an owned order."""
        with self._lock:
            order = self._orders.get(order_id)
            if order is None or order["owner_id"] != str(owner_id):
                raise rules.BadOrder("Order not found.", status=404, code="order_not_found")
            return self._public_snapshot(order)

    def start_cook(
        self,
        owner_id: str,
        order_id: str,
        ingredients: Iterable[str],
        allergies: Iterable[str] | None = None,
        servings: int = 2,
        *,
        request_id: str = "",
        player_game_id: str = "",
        run_id: str = "",
        run: int = 0,
    ) -> dict:
        """Validate inputs, acquire the player's job slot atomically, and cook in background."""
        if not isinstance(servings, int) or servings < 1 or servings > 12:
            raise rules.BadOrder("Servings must be between 1 and 12.", status=400, code="invalid_servings")

        cleaned_ingredients = rules.clean_ingredients(ingredients)
        cleaned_allergies = rules.clean_allergies(allergies)
        owner_key = str(owner_id)

        with self._lock:
            order = self._orders.get(order_id)
            if order is None or order["owner_id"] != owner_key:
                raise rules.BadOrder("Order not found.", status=404, code="order_not_found")
            if order["status"] != "draft":
                raise rules.BadOrder(
                    "This order has already been submitted.",
                    status=409,
                    code="order_already_started",
                )
            if owner_key in self._active_by_player:
                raise rules.BadOrder(
                    "You already have a cooking job running.",
                    status=409,
                    code="game_busy",
                )

            self._active_by_player[owner_key] = order_id
            order["status"] = "queued"
            order["progress"].append("Order queued for the kitchen.")
            snapshot = self._public_snapshot(order)

        worker = threading.Thread(
            target=copy_context().run,
            args=(
                self._run_job,
                owner_key,
                order_id,
                cleaned_ingredients,
                cleaned_allergies,
                servings,
                request_id,
                player_game_id,
                run_id,
                run,
            ),
            daemon=True,
        )
        worker.start()
        return snapshot

    def _run_job(
        self,
        owner_key: str,
        order_id: str,
        ingredients: list[str],
        allergies: list[str],
        servings: int,
        request_id: str,
        player_game_id: str,
        run_id: str,
        run: int,
    ) -> None:
        log_player = player_game_id or owner_key
        silence_logs = os.environ.get("ARCADE_SILENCE_LOGS", "").strip() == "1"
        if not silence_logs:
            logs.log_event(
                "job_started",
                level="INFO",
                service="kitchen",
                request_id=request_id,
                player_id=log_player,
                game="kitchen",
                game_id=order_id,
                outcome="queued",
            )
        def _on_progress(status: str, message: str, state: flow.CookState) -> None:
            with self._lock:
                order = self._orders.get(order_id)
                if order is None:
                    return
                order["stage"] = status
                if status in ("inspecting", "cooking", "redo", "reviewing", "judging"):
                    order["status"] = "redo" if status == "redo" else "cooking"
                order["attempt"] = state.attempt
                order["usable"] = list(state.usable)
                order["rejected"] = list(state.rejected)
                if message and (not order["progress"] or order["progress"][-1] != message):
                    order["progress"].append(message)

        try:
            cooking_flow = flow.CookingFlow(on_progress=_on_progress)
            cooking_flow.kickoff(
                inputs={
                    "ingredients": ingredients,
                    "allergies": allergies,
                    "servings": servings,
                    "run_id": run_id,
                    "request_id": request_id,
                    "player_id": owner_key,
                    "run_num": run,
                }
            )
            state = cooking_flow.state
            outcome = state.outcome or "refused"
            served = state.served if outcome == "served" else None
            redos = max(0, int(state.attempt) - 1)
            if outcome == "served" and served is not None:
                points = int(served["verdict"]["score"])
                term = {
                    "game": "kitchen",
                    "game_ref": order_id,
                    "outcome": "served",
                    "points": points,
                    "effort": redos,
                }
            else:
                outcome = "refused"
                served = None
                term = {
                    "game": "kitchen",
                    "game_ref": order_id,
                    "outcome": "refused",
                    "points": 0,
                    "effort": redos,
                }

            with self._lock:
                order = self._orders[order_id]
                order["status"] = outcome
                order["stage"] = outcome
                order["attempt"] = int(state.attempt)
                order["usable"] = list(state.usable)
                order["rejected"] = list(state.rejected)
                order["rounds"] = list(state.rounds)
                order["served"] = served
                order["reason"] = state.reason
                order["terminal_result"] = term
            if not silence_logs:
                for rd in state.rounds:
                    if rd.get("clashes"):
                        logs.log_event(
                            "allergy_check_failed",
                            level="WARNING",
                            service="kitchen",
                            request_id=request_id,
                            player_id=log_player,
                            game="kitchen",
                            game_id=order_id,
                            step=f"attempt_{rd.get('attempt', state.attempt)}",
                            outcome="rejected",
                        )
                logs.log_event(
                    "job_completed",
                    level="INFO",
                    service="kitchen",
                    request_id=request_id,
                    player_id=log_player,
                    game="kitchen",
                    game_id=order_id,
                    outcome=outcome,
                    attempt=int(state.attempt),
                )
        except llm.ModelCallError as exc:
            with self._lock:
                order = self._orders[order_id]
                order["status"] = "failed"
                order["stage"] = "failed"
                order["served"] = None
                order["error"] = {"code": exc.code, "message": exc.message}
                if exc.retry_after:
                    order["error"]["retry_after"] = exc.retry_after
                order["reason"] = exc.message
                order["progress"].append("Cooking failed. Nothing was served.")
            if not silence_logs:
                logs.log_event(
                    "job_failed",
                    level="ERROR",
                    service="kitchen",
                    request_id=request_id,
                    player_id=log_player,
                    game="kitchen",
                    game_id=order_id,
                    outcome="timeout" if exc.status == 504 else "error",
                    category=exc.code,
                )
        except Exception as exc:
            with self._lock:
                order = self._orders[order_id]
                order["status"] = "failed"
                order["stage"] = "failed"
                order["served"] = None
                order["error"] = {
                    "code": "kitchen_error",
                    "message": "The kitchen encountered an unexpected error. Nothing was served.",
                }
                order["reason"] = "The kitchen encountered an unexpected error. Nothing was served."
                order["progress"].append("Cooking failed. Nothing was served.")
            if not silence_logs:
                logs.log_event(
                    "job_failed",
                    level="ERROR",
                    service="kitchen",
                    request_id=request_id,
                    player_id=log_player,
                    game="kitchen",
                    game_id=order_id,
                    outcome="error",
                    category=type(exc).__name__,
                )
        finally:
            with self._lock:
                if self._active_by_player.get(owner_key) == order_id:
                    self._active_by_player.pop(owner_key, None)
