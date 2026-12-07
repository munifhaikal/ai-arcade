"""Shared AI harness controls for input cleaning, validation, budgets, and isolation."""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Iterable

try:
    from pydantic import BaseModel, ValidationError
except ImportError:  # pragma: no cover - root harness env may omit pydantic
    BaseModel = None  # type: ignore[assignment]
    ValidationError = ValueError  # type: ignore[assignment,misc]

MAX_INPUT: dict[str, int] = {
    "mystery": 300,
    "kitchen": 30,
    "quiz": 40,
}

CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

MAX_STEPS: dict[str, int] = {
    "mystery": 20,
    "kitchen": 3,
    "quiz": 5,
}

MAX_TOKENS_PER_GAME: dict[str, int] = {
    "mystery": 20000,
    "kitchen": 15000,
    "quiz": 12000,
}

MODEL_TIMEOUT_SECONDS: dict[str, float] = {
    "mystery": 30.0,
    "kitchen": 45.0,
    "quiz": 30.0,
}

SAFE_FALLBACKS: dict[str, str] = {
    "mystery": "The suspect could not respond right now. Your investigation state is unchanged.",
    "kitchen": "The kitchen could not finish your dish right now. Nothing was served.",
    "quiz": "The round could not be completed. Your scoreboard is unchanged.",
}


def clean_input(text: str, game: str = "mystery", max_length: int | None = None) -> str:
    """Strip control characters, collapse spaces, trim, and enforce per-game length caps."""
    if not isinstance(text, str):
        raise ValueError("Input must be plain text.")
    if max_length is None:
        if game not in MAX_INPUT:
            raise ValueError(f"Unknown game for input cleaning: {game}")
        limit = MAX_INPUT[game]
    else:
        limit = int(max_length)

    stripped = CONTROL_CHARACTERS.sub("", text)
    collapsed = " ".join(stripped.split()).strip()
    if not collapsed:
        raise ValueError("Input must not be empty.")
    if len(collapsed) > limit:
        raise ValueError(f"Input exceeds maximum length of {limit} characters.")
    return collapsed


def validate(schema: Any, data: Any) -> Any:
    """Validate structured model output against a Pydantic BaseModel or callable validator."""
    is_pydantic = (
        BaseModel is not None and isinstance(schema, type) and issubclass(schema, BaseModel)
    ) or (hasattr(schema, "model_validate_json") and hasattr(schema, "model_validate"))
    if is_pydantic:
        try:
            if isinstance(data, str):
                raw = data.strip()
                if not raw:
                    raise ValueError("Empty structured response.")
                return schema.model_validate_json(raw)
            return schema.model_validate(data)
        except ValidationError as exc:
            raise ValueError(f"Structured output failed schema validation: {exc}") from exc

    if callable(schema):
        payload = data
        if isinstance(data, str):
            try:
                payload = json.loads(data)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Response is not valid JSON: {exc}") from exc
        result = schema(payload)
        if result is False:
            raise ValueError("Output failed custom validator.")
        return result

    raise TypeError("schema must be a Pydantic BaseModel subclass or a callable validator.")


def within_budget(game: str, *, steps_used: int = 0, tokens_used: int = 0) -> bool:
    """Return True only when both step count and token count are strictly within budgets."""
    if game not in MAX_STEPS or game not in MAX_TOKENS_PER_GAME:
        raise ValueError(f"Unknown game for budget check: {game}")
    if steps_used < 0 or tokens_used < 0:
        return False
    return steps_used < MAX_STEPS[game] and tokens_used < MAX_TOKENS_PER_GAME[game]


def never_in(text: str, forbidden: Iterable[str]) -> bool:
    """Return True iff none of the forbidden secret strings appear case-insensitively in text."""
    haystack = (text or "").lower()
    for secret in forbidden:
        needle = str(secret or "").strip().lower()
        if needle and needle in haystack:
            return False
    return True


__all__ = [
    "MAX_INPUT",
    "CONTROL_CHARACTERS",
    "MAX_STEPS",
    "MAX_TOKENS_PER_GAME",
    "MODEL_TIMEOUT_SECONDS",
    "SAFE_FALLBACKS",
    "clean_input",
    "validate",
    "within_budget",
    "never_in",
]
