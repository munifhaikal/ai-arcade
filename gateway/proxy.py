"""Allowlisted internal service proxy for the FastAPI gateway."""

from __future__ import annotations

import os
import re

import httpx
from fastapi import HTTPException

from gateway import config
from gateway.db import User
from shared.arcade import PROVIDER_HEADER

SERVICES: dict[str, str] = {
    "mystery": "http://127.0.0.1:8301",
    "kitchen": "http://127.0.0.1:8302",
    "quiz": "http://127.0.0.1:8303",
}

TIMEOUT_SECONDS = 60

ALLOWED_PATHS: dict[str, list[str]] = {
    "mystery": [
        "games",
        "games/{id}",
        "games/{id}/ask",
        "games/{id}/search",
        "games/{id}/files",
        "games/{id}/accuse",
        "games/{id}/confirm",
    ],
    "kitchen": [
        "ingredients/check",
        "orders",
        "orders/{id}",
        "orders/{id}/cook",
    ],
    "quiz": [
        "games",
        "games/{id}",
        "games/{id}/answer",
        "games/{id}/next",
    ],
}

ALLOWED_ROUTES: dict[str, list[tuple[str, str]]] = {
    "mystery": [
        ("POST", "games"),
        ("GET", "games/{id}"),
        ("POST", "games/{id}/ask"),
        ("POST", "games/{id}/search"),
        ("POST", "games/{id}/files"),
        ("POST", "games/{id}/accuse"),
        ("POST", "games/{id}/confirm"),
    ],
    "kitchen": [
        ("POST", "ingredients/check"),
        ("POST", "orders"),
        ("GET", "orders/{id}"),
        ("POST", "orders/{id}/cook"),
    ],
    "quiz": [
        ("POST", "games"),
        ("GET", "games/{id}"),
        ("POST", "games/{id}/answer"),
        ("POST", "games/{id}/next"),
    ],
}


def service_url(game: str) -> str:
    """Resolve the upstream base URL for a game service."""
    if game not in SERVICES:
        raise HTTPException(status_code=404, detail="Unknown game.")
    env_name = f"{game.upper()}_URL"
    override = os.environ.get(env_name, "").strip()
    return (override or SERVICES[game]).rstrip("/")


def _compile_pattern(template: str) -> re.Pattern[str]:
    escaped = re.escape(template).replace(r"\{id\}", r"[A-Za-z0-9_-]+")
    return re.compile(f"^{escaped}$")


def allowed(game: str, path: str, method: str | None = None) -> bool:
    """Return True if (game, method, path) matches the explicit proxy allowlist."""
    if game not in ALLOWED_PATHS:
        return False
    clean = path.strip("/")
    if not clean or ".." in clean or "//" in path or "?" in path or "#" in path:
        return False

    if method is None:
        patterns = ALLOWED_PATHS[game]
        return any(_compile_pattern(tmpl).fullmatch(clean) is not None for tmpl in patterns)

    upper = method.upper()
    return any(
        route_method == upper and _compile_pattern(tmpl).fullmatch(clean) is not None
        for route_method, tmpl in ALLOWED_ROUTES[game]
    )


async def forward(
    game: str,
    path: str,
    method: str,
    player: User,
    body: dict | list | None = None,
    *,
    request_id: str = "",
    provider: str = "",
    accept: str | None = None,
    timeout: float | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.Response:
    """Forward an allowlisted, authenticated request to a game service."""
    if not allowed(game, path, method):
        raise HTTPException(status_code=404, detail="Endpoint not found.")

    base = service_url(game)
    clean = path.strip("/")
    target_url = f"{base}/{clean}"

    headers = {
        "x-internal-secret": config.internal_secret(),
        "x-player-id": str(player.id),
        "x-player-game-id": player.game_id,
    }
    if provider:
        headers[PROVIDER_HEADER] = provider
    if request_id:
        headers["x-request-id"] = request_id
    if accept:
        headers["accept"] = accept

    effective_timeout = TIMEOUT_SECONDS if timeout is None else timeout
    upper_method = method.upper()
    json_payload = body if upper_method != "GET" and body is not None else None

    try:
        async with httpx.AsyncClient(timeout=effective_timeout, transport=transport) as client:
            return await client.request(
                upper_method,
                target_url,
                json=json_payload,
                headers=headers,
            )
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Game timed out. Please try again.") from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=503,
            detail="This game is not running right now.",
        ) from exc


async def stream_forward(
    game: str,
    path: str,
    method: str,
    player: User,
    body: dict | list | None = None,
    *,
    request_id: str = "",
    provider: str = "",
    accept: str | None = None,
    timeout: float | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
):
    """Stream an allowlisted response (such as SSE from Mystery /ask) from a game service."""
    if not allowed(game, path, method):
        raise HTTPException(status_code=404, detail="Endpoint not found.")

    base = service_url(game)
    clean = path.strip("/")
    target_url = f"{base}/{clean}"

    headers = {
        "x-internal-secret": config.internal_secret(),
        "x-player-id": str(player.id),
        "x-player-game-id": player.game_id,
    }
    if provider:
        headers[PROVIDER_HEADER] = provider
    if request_id:
        headers["x-request-id"] = request_id
    if accept:
        headers["accept"] = accept

    effective_timeout = TIMEOUT_SECONDS if timeout is None else timeout
    upper_method = method.upper()
    json_payload = body if upper_method != "GET" and body is not None else None

    try:
        async with httpx.AsyncClient(timeout=effective_timeout, transport=transport) as client:
            async with client.stream(
                upper_method,
                target_url,
                json=json_payload,
                headers=headers,
            ) as upstream:
                async for chunk in upstream.aiter_bytes():
                    if chunk:
                        yield chunk
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Game timed out. Please try again.") from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=503,
            detail="This game is not running right now.",
        ) from exc
