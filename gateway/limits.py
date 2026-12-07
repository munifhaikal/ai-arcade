"""Server-side sliding-window rate limiters (Redis and single-process memory) and daily budgets."""

from __future__ import annotations

import math
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Callable, Protocol

import redis
from fastapi import HTTPException, Request

from gateway import config


class RateLimiter(Protocol):
    clock: Callable[[], float]

    def check(self, key: str, limit: int, window: int) -> tuple[bool, int]: ...

    def record(self, key: str, window: int) -> None: ...

    def take(self, key: str, limit: int, window: int) -> None: ...

    def reset(self, key: str) -> None: ...

    def increment_counter(
        self,
        key: str,
        limit: int,
        ttl_seconds: int,
        count: int = 1,
        message: str = "Daily model budget reached.",
    ) -> int: ...

    def reserve_tokens(
        self, key: str, reservation_id: str, amount: int, limit: int, ttl_seconds: int
    ) -> tuple[bool, int, int]: ...

    def settle_tokens(self, key: str, reservation_id: str, actual: int) -> tuple[bool, int]: ...

    def token_usage(self, key: str) -> tuple[int, int]: ...


def too_many(wait: float, message: str = "Too many requests. Please wait a moment.") -> HTTPException:
    """Build a 429 HTTPException with a positive integer Retry-After header."""
    retry_after = str(max(1, int(math.ceil(wait))))
    return HTTPException(status_code=429, detail=message, headers={"Retry-After": retry_after})


class MemoryRateLimiter:
    """Thread-safe sliding-window rate limiter for single-process Player mode and tests."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = {}
        self._counters: dict[str, tuple[int, float]] = {}
        self._token_counters: dict[str, tuple[int, float]] = {}
        self._reservations: dict[str, tuple[str, int]] = {}

    def _prune(self, key: str, window: int, now_ts: float) -> deque[float]:
        bucket = self._events.setdefault(key, deque())
        cutoff = now_ts - window
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        return bucket

    def check(self, key: str, limit: int, window: int) -> tuple[bool, int]:
        now_ts = float(self.clock())
        with self._lock:
            bucket = self._prune(key, window, now_ts)
            if len(bucket) >= limit:
                wait = max(1, int(math.ceil(window - (now_ts - bucket[0]))))
                return False, wait
            return True, 0

    def record(self, key: str, window: int) -> None:
        now_ts = float(self.clock())
        with self._lock:
            bucket = self._prune(key, window, now_ts)
            bucket.append(now_ts)

    def take(self, key: str, limit: int, window: int) -> None:
        now_ts = float(self.clock())
        with self._lock:
            bucket = self._prune(key, window, now_ts)
            if len(bucket) >= limit:
                wait = max(1, int(math.ceil(window - (now_ts - bucket[0]))))
                raise too_many(wait)
            bucket.append(now_ts)

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def increment_counter(
        self,
        key: str,
        limit: int,
        ttl_seconds: int,
        count: int = 1,
        message: str = "Daily model budget reached.",
    ) -> int:
        if count <= 0:
            raise ValueError("count must be positive")
        now_ts = float(self.clock())
        with self._lock:
            used, expires_at = self._counters.get(key, (0, 0.0))
            if expires_at <= now_ts:
                used = 0
                expires_at = now_ts + ttl_seconds
            if used + count > limit:
                wait = max(1, int(math.ceil(expires_at - now_ts)))
                raise too_many(wait, message=message)
            used += count
            self._counters[key] = (used, expires_at)
            return limit - used

    # --- Daily model-token ledger (reserve before a call, settle after) ---

    def _live_tokens(self, key: str, now_ts: float, ttl_seconds: int = 0) -> tuple[int, float]:
        used, expires_at = self._token_counters.get(key, (0, 0.0))
        if expires_at <= now_ts:
            used, expires_at = 0, now_ts + ttl_seconds
        return used, expires_at

    def reserve_tokens(
        self, key: str, reservation_id: str, amount: int, limit: int, ttl_seconds: int
    ) -> tuple[bool, int, int]:
        """Atomically reserve `amount` tokens; return (allowed, used_after, seconds_to_reset)."""
        now_ts = float(self.clock())
        with self._lock:
            used, expires_at = self._live_tokens(key, now_ts, ttl_seconds)
            wait = max(1, int(math.ceil(expires_at - now_ts)))
            if used + amount > limit:
                return False, used, wait
            used += amount
            self._token_counters[key] = (used, expires_at)
            self._reservations[reservation_id] = (key, amount)
            return True, used, wait

    def settle_tokens(self, key: str, reservation_id: str, actual: int) -> tuple[bool, int]:
        """Replace a reservation with the provider-reported usage. Unknown or repeated ids are no-ops."""
        now_ts = float(self.clock())
        with self._lock:
            held = self._reservations.pop(reservation_id, None)
            used, expires_at = self._live_tokens(key, now_ts)
            if held is None or held[0] != key:
                return False, used
            used = max(0, used + int(actual) - held[1])
            if expires_at > now_ts:
                self._token_counters[key] = (used, expires_at)
            return True, used

    def token_usage(self, key: str) -> tuple[int, int]:
        now_ts = float(self.clock())
        with self._lock:
            used, expires_at = self._live_tokens(key, now_ts)
            return used, max(0, int(math.ceil(expires_at - now_ts)))


_RESERVE_LUA = """
local used = tonumber(redis.call('GET', KEYS[1]) or '0')
local ttl = redis.call('TTL', KEYS[1])
if ttl < 0 then ttl = tonumber(ARGV[3]) end
if used + tonumber(ARGV[1]) > tonumber(ARGV[2]) then
  return {0, used, ttl}
end
used = redis.call('INCRBY', KEYS[1], ARGV[1])
redis.call('EXPIRE', KEYS[1], ttl)
redis.call('HSET', KEYS[2], ARGV[4], ARGV[1])
redis.call('EXPIRE', KEYS[2], ttl)
return {1, used, ttl}
"""

_SETTLE_LUA = """
local reserved = redis.call('HGET', KEYS[2], ARGV[1])
local used = tonumber(redis.call('GET', KEYS[1]) or '0')
if not reserved then
  return {0, used}
end
redis.call('HDEL', KEYS[2], ARGV[1])
used = used + tonumber(ARGV[2]) - tonumber(reserved)
if used < 0 then used = 0 end
if redis.call('EXISTS', KEYS[1]) == 1 then
  redis.call('SET', KEYS[1], used, 'KEEPTTL')
end
return {1, used}
"""


class RedisRateLimiter:
    """Redis ZSET sliding-window rate limiter shared across gateway workers."""

    def __init__(
        self,
        redis_url: str,
        clock: Callable[[], float] = time.time,
        prefix: str = "arcade:rl:",
    ) -> None:
        self.clock = clock
        self.prefix = prefix
        self.client = redis.Redis.from_url(redis_url, decode_responses=True)

    def _k(self, key: str) -> str:
        return f"{self.prefix}{key}"

    def check(self, key: str, limit: int, window: int) -> tuple[bool, int]:
        now_ts = float(self.clock())
        cutoff = now_ts - window
        rkey = self._k(key)
        pipe = self.client.pipeline()
        pipe.zremrangebyscore(rkey, "-inf", cutoff)
        pipe.zcard(rkey)
        pipe.zrange(rkey, 0, 0, withscores=True)
        _, count, oldest = pipe.execute()
        if int(count) >= limit:
            oldest_ts = float(oldest[0][1]) if oldest else now_ts
            wait = max(1, int(math.ceil(window - (now_ts - oldest_ts))))
            return False, wait
        return True, 0

    def record(self, key: str, window: int) -> None:
        now_ts = float(self.clock())
        cutoff = now_ts - window
        rkey = self._k(key)
        member = f"{now_ts:.6f}:{uuid.uuid4().hex[:8]}"
        pipe = self.client.pipeline()
        pipe.zremrangebyscore(rkey, "-inf", cutoff)
        pipe.zadd(rkey, {member: now_ts})
        pipe.expire(rkey, window + 1)
        pipe.execute()

    def take(self, key: str, limit: int, window: int) -> None:
        allowed, wait = self.check(key, limit, window)
        if not allowed:
            raise too_many(wait)
        self.record(key, window)

    def reset(self, key: str) -> None:
        self.client.delete(self._k(key))

    def increment_counter(
        self,
        key: str,
        limit: int,
        ttl_seconds: int,
        count: int = 1,
        message: str = "Daily model budget reached.",
    ) -> int:
        if count <= 0:
            raise ValueError("count must be positive")
        rkey = self._k(f"counter:{key}")
        current = int(self.client.get(rkey) or 0)
        if current + count > limit:
            ttl = self.client.ttl(rkey)
            wait = max(1, int(ttl) if ttl and ttl > 0 else ttl_seconds)
            raise too_many(wait, message=message)
        new_val = int(self.client.incrby(rkey, count))
        if new_val == count:
            self.client.expire(rkey, ttl_seconds)
        if new_val > limit:
            self.client.decrby(rkey, count)
            ttl = self.client.ttl(rkey)
            wait = max(1, int(ttl) if ttl and ttl > 0 else ttl_seconds)
            raise too_many(wait, message=message)
        return limit - new_val

    # --- Daily model-token ledger: Lua scripts make check+reserve and settle atomic ---

    def _token_keys(self, key: str) -> list[str]:
        return [self._k(f"tokens:{key}"), self._k(f"tokens:{key}:held")]

    def reserve_tokens(
        self, key: str, reservation_id: str, amount: int, limit: int, ttl_seconds: int
    ) -> tuple[bool, int, int]:
        allowed, used, ttl = self.client.eval(
            _RESERVE_LUA, 2, *self._token_keys(key), int(amount), int(limit), int(ttl_seconds), reservation_id
        )
        return bool(int(allowed)), int(used), max(1, int(ttl))

    def settle_tokens(self, key: str, reservation_id: str, actual: int) -> tuple[bool, int]:
        settled, used = self.client.eval(_SETTLE_LUA, 2, *self._token_keys(key), reservation_id, int(actual))
        return bool(int(settled)), int(used)

    def token_usage(self, key: str) -> tuple[int, int]:
        counter = self._token_keys(key)[0]
        used = int(self.client.get(counter) or 0)
        ttl = int(self.client.ttl(counter))
        return used, max(0, ttl)


_DEFAULT_LIMITER: RateLimiter | None = None


def build_limiter(
    redis_url: str | None = None,
    clock: Callable[[], float] = time.time,
) -> RateLimiter:
    """Create a Redis limiter when REDIS_URL is configured, else a memory limiter."""
    import os

    url = (redis_url if redis_url is not None else os.environ.get("REDIS_URL", "")).strip()
    if url:
        return RedisRateLimiter(url, clock=clock)
    return MemoryRateLimiter(clock=clock)


def get_default_limiter() -> RateLimiter:
    global _DEFAULT_LIMITER
    if _DEFAULT_LIMITER is None:
        _DEFAULT_LIMITER = build_limiter()
    return _DEFAULT_LIMITER


def _resolve_rule(rule: str) -> tuple[int, int]:
    if rule not in config.LIMITS:
        raise KeyError(f"Unknown rate-limit rule: {rule}")
    return config.LIMITS[rule]


def check_limit(rule: str, who: str, *, limiter: RateLimiter | None = None) -> tuple[bool, int]:
    """Check whether an action is allowed under the rule without recording a hit."""
    limit, window = _resolve_rule(rule)
    active = limiter or get_default_limiter()
    return active.check(f"{rule}:{who}", limit, window)


def record_hit(rule: str, who: str, *, limiter: RateLimiter | None = None) -> None:
    """Record one attempt for a rule key (e.g., failed sign-in)."""
    _, window = _resolve_rule(rule)
    active = limiter or get_default_limiter()
    active.record(f"{rule}:{who}", window)


def reset_limit(rule: str, who: str, *, limiter: RateLimiter | None = None) -> None:
    """Clear recorded attempts for a rule key (e.g., on successful sign-in)."""
    active = limiter or get_default_limiter()
    active.reset(f"{rule}:{who}")


def take(rule: str, who: str, *, limiter: RateLimiter | None = None) -> None:
    """Consume one slot under the configured rule or raise 429 with Retry-After."""
    limit, window = _resolve_rule(rule)
    active = limiter or get_default_limiter()
    active.take(f"{rule}:{who}", limit, window)


BUDGET_MESSAGE = (
    "You've used today's AI budget. Your games are saved; try again after the daily reset "
    "(midnight UTC) in about {wait}."
)


def _utc_day(now_ts: float) -> tuple[str, int]:
    """Return the UTC day key and the seconds until the next UTC midnight."""
    utc_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
    midnight = datetime(utc_dt.year, utc_dt.month, utc_dt.day, tzinfo=timezone.utc).timestamp() + 86400
    return utc_dt.strftime("%Y-%m-%d"), max(1, int(math.ceil(midnight - now_ts)))


def _friendly_wait(seconds: int) -> str:
    hours, rem = divmod(max(1, seconds), 3600)
    minutes = max(1, math.ceil(rem / 60)) if hours == 0 else rem // 60
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def _budget_key(player_id: str | int, day: str) -> str:
    return f"daily_tokens:{player_id}:{day}"


def reserve_model_tokens(
    player_id: str | int,
    tokens: int,
    *,
    limiter: RateLimiter | None = None,
    now: float | None = None,
) -> dict:
    """Reserve an estimated token amount for one model call before it is sent.

    The check and the reservation are one atomic step (a Lua script in Redis, a lock in memory),
    so parallel or background calls for the same player can never overspend together.
    Raises 429 with Retry-After (seconds to the next UTC midnight) when the reservation would not fit.
    """
    if tokens <= 0:
        raise ValueError("tokens must be positive")
    active = limiter or get_default_limiter()
    now_ts = float(now) if now is not None else float(active.clock())
    day, ttl = _utc_day(now_ts)
    limit = config.daily_model_tokens()
    reservation_id = f"{day}:{uuid.uuid4().hex}"
    allowed, used, wait = active.reserve_tokens(_budget_key(player_id, day), reservation_id, int(tokens), limit, ttl)
    if not allowed:
        raise too_many(wait, message=BUDGET_MESSAGE.format(wait=_friendly_wait(wait)))
    return {"reservation_id": reservation_id, "used": used, "limit": limit, "remaining": max(0, limit - used)}


def settle_model_tokens(
    player_id: str | int,
    reservation_id: str,
    actual_tokens: int,
    *,
    limiter: RateLimiter | None = None,
) -> dict:
    """Swap a reservation for the provider-reported usage (input + output tokens)."""
    active = limiter or get_default_limiter()
    day = reservation_id.split(":", 1)[0]
    limit = config.daily_model_tokens()
    settled, used = active.settle_tokens(_budget_key(player_id, day), reservation_id, max(0, int(actual_tokens)))
    return {"settled": settled, "used": used, "limit": limit, "remaining": max(0, limit - used)}


def model_token_usage(
    player_id: str | int, *, limiter: RateLimiter | None = None, now: float | None = None
) -> dict:
    """Return today's committed usage (settled calls plus open reservations) for one player."""
    active = limiter or get_default_limiter()
    now_ts = float(now) if now is not None else float(active.clock())
    day, reset_in = _utc_day(now_ts)
    used, _ = active.token_usage(_budget_key(player_id, day))
    limit = config.daily_model_tokens()
    return {"used": used, "limit": limit, "remaining": max(0, limit - used), "resets_in_seconds": reset_in}


def client_ip(request: Request) -> str:
    """Extract client IP, trusting X-Forwarded-For only from configured proxy IPs."""
    peer = request.client.host if request.client else "unknown"
    trusted = config.trusted_proxies()
    if peer in trusted:
        forwarded = request.headers.get("x-forwarded-for", "").strip()
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if first:
                return first
    return peer
