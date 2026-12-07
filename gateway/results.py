"""Server-owned per-game result recording and leaderboard ranking."""

from __future__ import annotations

import copy
import threading
import time
from typing import Callable

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from gateway.db import Result, User

GAMES = ["mystery", "kitchen", "quiz"]
BOARD_SIZE = 10
CACHE_SECONDS = 30

RANKING: dict[str, str] = {
    "mystery": "Most cases solved, then fewest questions used.",
    "kitchen": "Highest total critic score for served dishes, then fewest redos.",
    "quiz": "Most total points across finished games, then most games finished.",
}

_CACHE_LOCK = threading.Lock()
_CACHE: dict[tuple[int, str], tuple[float, list[tuple[int, dict]]]] = {}


def invalidate_cache(game: str | None = None) -> None:
    """Clear cached leaderboard rankings for one game or all games."""
    with _CACHE_LOCK:
        if game is None:
            _CACHE.clear()
        else:
            for key in [k for k in _CACHE if k[1] == game]:
                _CACHE.pop(key, None)


def record_result(
    db: Session,
    user_id: int,
    game: str,
    game_ref: str,
    outcome: str,
    points: int,
    effort: int,
) -> bool:
    """Persist a terminal game result idempotently by unique game_ref."""
    if game not in GAMES:
        raise ValueError(f"Unsupported game for result recording: {game}")
    ref = str(game_ref).strip()
    if not ref:
        raise ValueError("game_ref must not be empty")

    row = Result(
        user_id=int(user_id),
        game=game,
        game_ref=ref,
        outcome=str(outcome),
        points=int(points),
        effort=int(effort),
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return False

    invalidate_cache(game)
    return True


def _compute_ranked(db: Session, game: str) -> list[tuple[int, dict]]:
    stmt = (
        select(Result, User)
        .join(User, Result.user_id == User.id)
        .where(Result.game == game)
    )
    rows = db.execute(stmt).all()

    agg: dict[int, dict] = {}
    for res, user in rows:
        bucket = agg.setdefault(
            user.id,
            {
                "user_id": user.id,
                "username": user.username,
                "game_id": user.game_id,
                "primary": 0,
                "secondary": 0,
            },
        )
        if game == "mystery":
            if res.outcome == "won":
                bucket["primary"] += 1
                bucket["secondary"] += int(res.effort)
        elif game == "kitchen":
            if res.outcome == "served":
                bucket["primary"] += int(res.points)
                bucket["secondary"] += int(res.effort)
        elif game == "quiz":
            if res.outcome == "finished":
                bucket["primary"] += int(res.points)
                bucket["secondary"] += 1

    items = list(agg.values())
    if game == "mystery":
        items.sort(key=lambda b: (-b["primary"], b["secondary"], b["user_id"]))
        p_label, s_label = "Cases Solved", "Questions Used"
    elif game == "kitchen":
        items.sort(key=lambda b: (-b["primary"], b["secondary"], b["user_id"]))
        p_label, s_label = "Total Critic Score", "Redos"
    else:
        items.sort(key=lambda b: (-b["primary"], -b["secondary"], b["user_id"]))
        p_label, s_label = "Total Points", "Games Finished"

    ranked: list[tuple[int, dict]] = []
    for idx, item in enumerate(items, start=1):
        ranked.append(
            (
                item["user_id"],
                {
                    "rank": idx,
                    "username": item["username"],
                    "game_id": item["game_id"],
                    "primary_label": p_label,
                    "primary_value": item["primary"],
                    "secondary_label": s_label,
                    "secondary_value": item["secondary"],
                },
            )
        )
    return ranked


def board(
    db: Session,
    game: str,
    player_id: int,
    *,
    clock: Callable[[], float] | None = None,
) -> dict:
    """Return the Top 10 leaderboard for one game plus the caller's own rank."""
    if game not in GAMES:
        raise HTTPException(status_code=404, detail="Unknown game leaderboard.")

    now_ts = float(clock()) if clock is not None else time.time()
    cache_key = (id(db.get_bind()), game)

    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
        if cached is not None and (now_ts - cached[0]) < CACHE_SECONDS:
            ranked = cached[1]
        else:
            ranked = None

    if ranked is None:
        ranked = _compute_ranked(db, game)
        with _CACHE_LOCK:
            _CACHE[cache_key] = (now_ts, ranked)

    entries = [copy.deepcopy(entry) for _, entry in ranked[:BOARD_SIZE]]
    my_rank = None
    for uid, entry in ranked:
        if uid == int(player_id):
            my_rank = copy.deepcopy(entry)
            break

    return {
        "game": game,
        "ranking_rule": RANKING[game],
        "entries": entries,
        "my_rank": my_rank,
    }
