"""Per-player daily model-token budget, enforced before every model call.

The gateway owns the ledger (gateway/limits.py). Game services call it here:

    with budget.model_call("quiz", "host", estimate) as call:
        reply = provider(...)
        call.actual = input_tokens + output_tokens   # provider-reported usage

1. Before the provider is called, `reserve` asks the gateway to hold `estimate` tokens for the player
   bound to this request. The gateway checks and holds atomically, so parallel calls (the Quiz panel)
   and background work (the Kitchen job thread) cannot overspend together.
2. If the hold does not fit, BudgetExceeded is raised and the provider is never called.
3. After the call, `settle` swaps the hold for the provider-reported usage. If the call failed and no
   usage is known, the hold is kept (charged), because a failed or timed-out call may still be billed.

The player comes from the verified gateway headers (`player_scope`, entered by each service's request
middleware). Code running with no player bound (unit tests of pure helpers, offline evals, benchmark
scripts that call the service functions directly) is not charged. Gateway-forwarded requests always
carry a player, so every gameplay call is charged.
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx

from shared.arcade import setting, verify_gateway_headers

log = logging.getLogger("arcade.budget")

# Output tokens assumed for the reservation when a call sets no explicit cap; settle corrects it.
DEFAULT_OUTPUT_ESTIMATE = 1024
RESERVE_TIMEOUT_SECONDS = 5.0
_player: ContextVar[str] = ContextVar("arcade_budget_player", default="")
_request_id: ContextVar[str] = ContextVar("arcade_budget_request_id", default="")


class BudgetExceeded(RuntimeError):
    """The player's daily model budget cannot cover this call. The model was not called."""

    status = 429
    code = "daily_budget_reached"

    def __init__(self, message: str, retry_after: int) -> None:
        super().__init__(message)
        self.message = message
        self.retry_after = max(1, int(retry_after))


class BudgetUnavailable(RuntimeError):
    """The budget ledger could not be reached. The call is refused (fail closed) so spend stays bounded."""

    status = 503
    code = "budget_unavailable"

    def __init__(self, message: str = "The arcade can't check your AI budget right now. Please try again shortly.") -> None:
        super().__init__(message)
        self.message = message
        self.retry_after = 5


@dataclass
class Reservation:
    player_id: str
    reservation_id: str
    estimate: int
    game: str = ""
    step: str = ""
    actual: int | None = None
    settled: bool = False


@contextmanager
def player_scope(player_id: str, request_id: str = "") -> Iterator[None]:
    """Bind the verified internal player ID for the lifetime of a request or background job."""
    p_token = _player.set(str(player_id or "").strip())
    r_token = _request_id.set(str(request_id or ""))
    try:
        yield
    finally:
        _player.reset(p_token)
        _request_id.reset(r_token)


@contextmanager
def gateway_player_scope(headers: Mapping[str, str]) -> Iterator[None]:
    """Bind the player only when the internal secret verifies; otherwise leave no player bound."""
    player = ""
    try:
        player = verify_gateway_headers(headers.get("x-internal-secret", ""), headers.get("x-player-id", ""))
    except (PermissionError, RuntimeError):
        player = ""
    with player_scope(player, headers.get("x-request-id", "")):
        yield


def current_player() -> str:
    return _player.get()


def current_request_id() -> str:
    return _request_id.get()


def estimate_tokens(*texts: object, max_output: int | None = None) -> int:
    """Conservative pre-call estimate: about 4 characters per input token plus the output allowance."""
    chars = sum(len(str(t)) for t in texts if t is not None)
    output = DEFAULT_OUTPUT_ESTIMATE if not max_output else int(max_output)
    return max(1, math.ceil(chars / 4) + output)


# ---------------------------------------------------------------- ledger transports


class _LocalLedger:
    """In-process ledger used only when no gateway URL is configured (single-process tests).

    Mirrors the gateway's rules so behaviour is the same; it is not shared across processes.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._used: dict[str, int] = {}
        self._held: dict[str, tuple[str, int]] = {}

    @staticmethod
    def _day() -> tuple[str, int]:
        now = time.time()
        dt = datetime.fromtimestamp(now, tz=timezone.utc)
        midnight = datetime(dt.year, dt.month, dt.day, tzinfo=timezone.utc).timestamp() + 86400
        return dt.strftime("%Y-%m-%d"), max(1, int(midnight - now))

    def reserve(self, player_id: str, tokens: int) -> str:
        day, wait = self._day()
        limit = int(setting("DAILY_MODEL_TOKENS", "200000"))
        key = f"{player_id}:{day}"
        with self._lock:
            used = self._used.get(key, 0)
            if used + tokens > limit:
                raise BudgetExceeded(_message(wait), wait)
            self._used[key] = used + tokens
            rid = f"{day}:{uuid.uuid4().hex}"
            self._held[rid] = (key, tokens)
            return rid

    def settle(self, player_id: str, reservation_id: str, actual: int) -> None:
        with self._lock:
            held = self._held.pop(reservation_id, None)
            if held is None:
                return
            key, amount = held
            self._used[key] = max(0, self._used.get(key, 0) + actual - amount)

    def reset(self) -> None:
        with self._lock:
            self._used.clear()
            self._held.clear()


_local = _LocalLedger()


def _message(wait: int) -> str:
    hours, rem = divmod(max(1, int(wait)), 3600)
    when = f"{hours} h {rem // 60} min" if hours else f"{max(1, math.ceil(rem / 60))} min"
    return (
        "You've used today's AI budget. Your games are saved; try again after the daily reset "
        f"(midnight UTC) in about {when}."
    )


def _gateway_url() -> str:
    return os.environ.get("GATEWAY_INTERNAL_URL", "").strip().rstrip("/")


# A test can replace this with an httpx.MockTransport or an ASGI transport for the real gateway app.
transport: httpx.BaseTransport | None = None


def _post(path: str, body: dict) -> httpx.Response:
    headers = {"x-internal-secret": setting("INTERNAL_SECRET"), "x-request-id": _request_id.get()}
    with httpx.Client(base_url=_gateway_url() or "http://gateway.invalid", timeout=RESERVE_TIMEOUT_SECONDS, transport=transport) as client:
        return client.post(path, json=body, headers=headers)


def reserve(estimate: int, *, game: str = "", step: str = "") -> Reservation | None:
    """Hold `estimate` tokens for the bound player before a model call. None when no player is bound."""
    player = _player.get()
    if not player:
        return None
    tokens = max(1, int(estimate))
    if not _gateway_url() and transport is None:
        return Reservation(player, _local.reserve(player, tokens), tokens, game, step)
    try:
        resp = _post("/internal/budget/reserve", {"player_id": player, "tokens": tokens, "game": game, "step": step})
    except httpx.HTTPError as exc:
        log.warning("budget reserve failed: %s", type(exc).__name__)
        raise BudgetUnavailable() from exc
    if resp.status_code == 429:
        wait = int(resp.headers.get("Retry-After", "60") or 60)
        detail = ""
        try:
            data = resp.json()
            err = data.get("error") if isinstance(data.get("error"), dict) else {}
            detail = str(err.get("message") or data.get("detail") or "")
        except (ValueError, AttributeError):
            pass
        raise BudgetExceeded(detail or _message(wait), wait)
    if resp.status_code != 200:
        raise BudgetUnavailable()
    return Reservation(player, str(resp.json()["reservation_id"]), tokens, game, step)


def settle(res: Reservation | None, actual_tokens: int | None) -> None:
    """Replace the hold with provider-reported usage. With no usage known, the hold stays charged."""
    if res is None or res.settled:
        return
    res.settled = True
    if actual_tokens is None:
        return
    actual = max(0, int(actual_tokens))
    if not _gateway_url() and transport is None:
        _local.settle(res.player_id, res.reservation_id, actual)
        return
    try:
        _post(
            "/internal/budget/settle",
            {"player_id": res.player_id, "reservation_id": res.reservation_id, "actual_tokens": actual},
        )
    except httpx.HTTPError as exc:
        # The reservation stays charged, so a lost settle can only over-count, never overspend.
        log.warning("budget settle failed: %s", type(exc).__name__)


def find_budget_error(exc: BaseException | None) -> BudgetExceeded | BudgetUnavailable | None:
    """Find a budget refusal inside an exception chain or group.

    Frameworks wrap the original error: CrewAI re-raises, and ADK's ParallelAgent gathers the panel
    members' failures into an ExceptionGroup.
    """
    seen: set[int] = set()
    pending: list[BaseException] = [exc] if exc is not None else []
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, (BudgetExceeded, BudgetUnavailable)):
            return current
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)
        for linked in (current.__cause__, current.__context__):
            if linked is not None:
                pending.append(linked)
    return None


def usage_total(input_tokens: object, output_tokens: object) -> int | None:
    """Provider-reported total, or None when the provider reported nothing (keep the hold)."""
    total = int(input_tokens or 0) + int(output_tokens or 0)
    return total if total > 0 else None


@contextmanager
def model_call(game: str, step: str, estimate: int) -> Iterator[Reservation]:
    """Reserve before the provider call, settle after. Raises BudgetExceeded before any model call."""
    res = reserve(estimate, game=game, step=step)
    holder = res or Reservation("", "", int(estimate), game, step)
    try:
        yield holder
    finally:
        if res is not None:
            settle(res, holder.actual)
