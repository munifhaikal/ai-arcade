"""Test double for the gateway's /internal/budget routes, used by the game-service budget tests.

It applies the same rule as gateway/limits.py (atomic check-and-hold, settle swaps the hold for the
actual usage) and records every event in order, so a test can prove the reservation happened before
the provider call and that a refused call never reached the provider.
"""

from __future__ import annotations

import json
import threading
import uuid

import httpx


class FakeBudgetGateway:
    def __init__(self, limit: int, internal_secret: str) -> None:
        self.limit = limit
        self.secret = internal_secret
        self.used: dict[str, int] = {}
        self.held: dict[str, tuple[str, int]] = {}
        self.events: list[tuple] = []
        self.peak: dict[str, int] = {}
        self._lock = threading.Lock()

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-internal-secret") != self.secret:
            return httpx.Response(403, json={"detail": "forbidden"})
        body = json.loads(request.content)
        player = body["player_id"]
        with self._lock:
            if request.url.path == "/internal/budget/reserve":
                tokens = int(body["tokens"])
                used = self.used.get(player, 0)
                if used + tokens > self.limit:
                    self.events.append(("refused", player, tokens))
                    return httpx.Response(
                        429,
                        headers={"Retry-After": "3600"},
                        json={"error": {"code": "rate_limited", "message": "You've used today's AI budget."}},
                    )
                rid = f"2026-12-07:{uuid.uuid4().hex}"
                self.used[player] = used + tokens
                self.peak[player] = max(self.peak.get(player, 0), self.used[player])
                self.held[rid] = (player, tokens)
                self.events.append(("reserve", player, tokens))
                return httpx.Response(200, json={"reservation_id": rid, "remaining": self.limit - self.used[player]})
            if request.url.path == "/internal/budget/settle":
                held = self.held.pop(body["reservation_id"], None)
                if held is not None:
                    self.used[player] = max(0, self.used[player] + int(body["actual_tokens"]) - held[1])
                self.events.append(("settle", player, int(body["actual_tokens"])))
                return httpx.Response(200, json={"settled": held is not None, "used": self.used.get(player, 0)})
        return httpx.Response(404)

    def kinds(self) -> list[str]:
        return [e[0] for e in self.events]


def install(monkeypatch, budget_module, limit: int, internal_secret: str) -> FakeBudgetGateway:
    """Point shared.budget at a FakeBudgetGateway for one test."""
    fake = FakeBudgetGateway(limit, internal_secret)
    monkeypatch.setenv("GATEWAY_INTERNAL_URL", "http://gateway.test")
    monkeypatch.setattr(budget_module, "transport", httpx.MockTransport(fake.handle))
    return fake
