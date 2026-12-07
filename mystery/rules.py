"""Deterministic input cleaning, validation, and budget rules for Midnight Mansion."""

from __future__ import annotations

import re

from mystery import case

MAX_TOKENS_PER_GAME = 20000
CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class BadAction(ValueError):
    """Raised when a player action violates game rules, ownership, or budgets."""

    def __init__(self, message: str, status: int = 400, code: str = "bad_action") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def clean_question(text: str, max_len: int | None = None) -> str:
    """Strip control characters, collapse spaces, trim, and enforce length bounds."""
    limit = case.MAX_QUESTION_LENGTH if max_len is None else max_len
    if not isinstance(text, str):
        raise BadAction("Question must be plain text.", status=400, code="invalid_input")
    stripped = CONTROL_CHARACTERS.sub("", text)
    collapsed = " ".join(stripped.split()).strip()
    if len(collapsed) < 2:
        raise BadAction(
            "Please enter at least 2 characters for your question.",
            status=400,
            code="question_too_short",
        )
    if len(collapsed) > limit:
        raise BadAction(
            f"Question must be at most {limit} characters.",
            status=400,
            code="question_too_long",
        )
    return collapsed


def validate_suspect(suspect_id: str) -> dict:
    """Validate and return a public suspect entry."""
    if suspect_id not in case.SUSPECTS:
        raise BadAction("Unknown suspect selected.", status=400, code="unknown_suspect")
    return case.SUSPECTS[suspect_id]


def validate_room(room_id: str) -> dict:
    """Validate and return a public room entry."""
    if room_id not in case.INVESTIGATION_ROOMS:
        raise BadAction("Unknown room selected.", status=400, code="unknown_room")
    return case.INVESTIGATION_ROOMS[room_id]


def validate_weapon(weapon_id: str) -> dict:
    """Validate and return a public weapon entry."""
    if weapon_id not in case.WEAPONS:
        raise BadAction("Unknown weapon selected.", status=400, code="unknown_weapon")
    return case.WEAPONS[weapon_id]


def check_question_budget(questions_used: int, max_questions: int | None = None) -> None:
    """Enforce the per-case question cap."""
    cap = case.MAX_QUESTIONS if max_questions is None else max_questions
    if questions_used >= cap:
        raise BadAction(
            "No questions remain. You must make your accusation now.",
            status=400,
            code="question_limit_reached",
        )


def check_token_budget(tokens_used: int, max_tokens: int = MAX_TOKENS_PER_GAME) -> None:
    """Enforce the per-case token budget."""
    if tokens_used >= max_tokens:
        raise BadAction(
            "This investigation has reached its token budget. Please make your accusation.",
            status=400,
            code="token_budget_reached",
        )
