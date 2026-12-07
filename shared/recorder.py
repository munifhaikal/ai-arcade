"""Cross-process and in-memory model call recorder for AI Arcade."""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Union

from shared import logs, tracing

SinkTarget = Union[Callable[[dict], None], str, Path]

_LOCK = threading.Lock()
CALLS: list[dict] = []
_CUSTOM_SINK: SinkTarget | None = None

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS model_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game TEXT NOT NULL,
    run INTEGER NOT NULL DEFAULT 0,
    run_id TEXT NOT NULL DEFAULT '',
    step TEXT NOT NULL,
    started REAL NOT NULL,
    ended REAL NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL,
    latency_s REAL NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    outcome TEXT NOT NULL,
    retries INTEGER NOT NULL DEFAULT 0,
    model TEXT NOT NULL,
    request_id TEXT NOT NULL DEFAULT '',
    player_id TEXT NOT NULL DEFAULT '',
    service TEXT NOT NULL DEFAULT '',
    error_text TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_model_calls_run_id ON model_calls(run_id);
CREATE INDEX IF NOT EXISTS idx_model_calls_game ON model_calls(game);
CREATE INDEX IF NOT EXISTS idx_model_calls_request_id ON model_calls(request_id);
"""


def _iso_utc(ts: float) -> str:
    """Convert an epoch timestamp into an ISO-8601 UTC string."""
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _env_float(name: str, default: float = 0.0) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    return float(raw)


def _compute_cost(
    input_tokens: int,
    output_tokens: int,
    price_in: float | None = None,
    price_out: float | None = None,
) -> float:
    """Compute USD cost from token counts and per-million token prices."""
    p_in = _env_float("PRICE_INPUT_PER_M", 0.0) if price_in is None else float(price_in)
    p_out = _env_float("PRICE_OUTPUT_PER_M", 0.0) if price_out is None else float(price_out)
    return (input_tokens * p_in + output_tokens * p_out) / 1_000_000.0


class CallStore:
    """SQLite WAL-backed store for aggregating model calls across processes."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=15000;")
        mode = conn.execute("PRAGMA journal_mode;").fetchone()
        if not mode or str(mode[0]).lower() != "wal":
            conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _run_with_retry(self, fn):
        last_exc: Exception | None = None
        for attempt in range(5):
            try:
                return fn()
            except sqlite3.OperationalError as exc:
                last_exc = exc
                if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                    raise
                time.sleep(0.05 * (attempt + 1))
        assert last_exc is not None
        raise last_exc

    def _init_schema(self) -> None:
        def _op() -> None:
            conn = self._connect()
            try:
                conn.executescript(_SCHEMA_SQL)
                conn.commit()
            finally:
                conn.close()

        self._run_with_retry(_op)

    def append(self, entry: dict) -> None:
        """Persist a single recorded model call row."""
        def _op() -> None:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO model_calls (
                        game, run, run_id, step, started, ended, started_at, ended_at,
                        latency_s, input_tokens, output_tokens, cost_usd, outcome,
                        retries, model, request_id, player_id, service, error_text
                    ) VALUES (
                        :game, :run, :run_id, :step, :started, :ended, :started_at, :ended_at,
                        :latency_s, :input_tokens, :output_tokens, :cost_usd, :outcome,
                        :retries, :model, :request_id, :player_id, :service, :error_text
                    )
                    """,
                    entry,
                )
                conn.commit()
            finally:
                conn.close()

        self._run_with_retry(_op)

    def query(
        self,
        *,
        run_id: str | None = None,
        game: str | None = None,
        request_id: str | None = None,
    ) -> list[dict]:
        """Query persisted model call rows ordered by insertion ID."""
        clauses: list[str] = []
        params: list[object] = []
        if run_id is not None:
            clauses.append("run_id = ?")
            params.append(run_id)
        if game is not None:
            clauses.append("game = ?")
            params.append(game)
        if request_id is not None:
            clauses.append("request_id = ?")
            params.append(request_id)

        sql = "SELECT * FROM model_calls"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id ASC"

        conn = self._connect()
        try:
            rows = conn.execute(sql, params).fetchall()
            result: list[dict] = []
            for row in rows:
                item = dict(row)
                item["seconds"] = item["latency_s"]
                result.append(item)
            return result
        finally:
            conn.close()

    def clear(self) -> None:
        """Delete all recorded rows from this store."""
        conn = self._connect()
        try:
            conn.execute("DELETE FROM model_calls")
            conn.commit()
        finally:
            conn.close()


def set_sink(sink: SinkTarget | None) -> None:
    """Configure a custom callable or path sink for recorded calls, or reset to default."""
    global _CUSTOM_SINK
    with _LOCK:
        _CUSTOM_SINK = sink


def _dispatch_sink(target: SinkTarget, entry: dict) -> None:
    if callable(target):
        target(entry)
    else:
        CallStore(target).append(entry)


def record(
    game: str,
    step: str,
    started: float,
    input_tokens: int,
    output_tokens: int,
    model: str,
    outcome: str = "ok",
    retries: int = 0,
    *,
    ended: float | None = None,
    run: int = 0,
    run_id: str = "",
    request_id: str = "",
    player_id: str = "",
    service: str = "",
    cost_usd: float | None = None,
    error_text: str = "",
    sink: SinkTarget | None = None,
) -> dict:
    """Record a single model call in memory and to the configured cross-process sink."""
    ended_ts = time.time() if ended is None else float(ended)
    started_ts = float(started)
    latency_s = max(0.0, ended_ts - started_ts)
    resolved_cost = (
        _compute_cost(int(input_tokens), int(output_tokens))
        if cost_usd is None
        else float(cost_usd)
    )
    resolved_service = service or os.environ.get("SERVICE_NAME", "").strip()

    entry = {
        "game": game,
        "run": int(run),
        "run_id": run_id,
        "step": step,
        "started": started_ts,
        "ended": ended_ts,
        "started_at": _iso_utc(started_ts),
        "ended_at": _iso_utc(ended_ts),
        "latency_s": latency_s,
        "seconds": latency_s,
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
        "cost_usd": resolved_cost,
        "outcome": outcome,
        "retries": int(retries),
        "model": model,
        "request_id": request_id,
        "player_id": player_id,
        "service": resolved_service,
        "error_text": error_text,
    }

    with _LOCK:
        CALLS.append(entry)
        active_sink = sink if sink is not None else _CUSTOM_SINK

    if active_sink is not None:
        _dispatch_sink(active_sink, entry)
    else:
        env_path = os.environ.get("CALL_LOG_PATH", "").strip()
        if env_path:
            CallStore(env_path).append(entry)

    tracing.record_call(entry)

    if os.environ.get("ARCADE_SILENCE_LOGS", "").strip() != "1":
        log_extra: dict[str, object] = {
            "model": model,
            "input_tokens": int(input_tokens),
            "output_tokens": int(output_tokens),
            "latency_ms": round(latency_s * 1000.0, 2),
            "cost_usd": round(resolved_cost, 8),
            "retries": int(retries),
        }
        if error_text:
            log_extra["error_category"] = str(error_text)[:80]
        logs.log_event(
            "model_call",
            level="ERROR" if outcome != "ok" else "INFO",
            service=resolved_service or game,
            request_id=request_id,
            player_id=player_id,
            game=game,
            step=step,
            outcome=outcome,
            **log_extra,
        )

    return entry


def read_calls(
    sink_path: str | Path | None = None,
    *,
    run_id: str | None = None,
    game: str | None = None,
    request_id: str | None = None,
) -> list[dict]:
    """Read recorded model calls from the shared SQLite store."""
    resolved_path = sink_path or os.environ.get("CALL_LOG_PATH", "").strip()
    if not resolved_path:
        raise RuntimeError("CALL_LOG_PATH is not set and no sink_path was provided.")
    return CallStore(resolved_path).query(
        run_id=run_id,
        game=game,
        request_id=request_id,
    )


def clear_calls(sink_path: str | Path | None = None) -> None:
    """Clear in-memory calls and optionally clear the SQLite store at sink_path."""
    with _LOCK:
        CALLS.clear()
    if sink_path is not None:
        CallStore(sink_path).clear()
