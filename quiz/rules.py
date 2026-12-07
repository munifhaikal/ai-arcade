"""Deterministic topic validation, option shuffling, timer, and scoring rules."""

from __future__ import annotations

import random
import re
import unicodedata

from quiz.models import Question

ROUNDS = 5
ANSWER_SECONDS = 30
GRACE_SECONDS = 2
POINTS = 10
QUESTION_TRIES = 3
RECENT_QUESTION_LIMIT = 20
DEFAULT_TOPIC = "General Science"

TOPIC_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9 &'\-]{1,39}")
BLOCKED_TOPIC_WORDS = {
    "ignore",
    "instruction",
    "instructions",
    "system",
    "prompt",
    "answer",
    "key",
    "reveal",
}

_WORD_RE = re.compile(r"[a-z]+")
_QUESTION_WORD_RE = re.compile(r"[^\W_]+")
_QUESTION_FILLER = set("a an the what which who when where does do did is are was were of in on at to for as has have".split())


class BadMove(ValueError):
    """Raised when a quiz move violates topic, timing, or round rules."""

    def __init__(self, message: str, status: int = 400, code: str = "bad_move") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def clean_topic(topic: str | None) -> str:
    """Trim, collapse whitespace, and validate a quiz topic against pattern and blocked words."""
    if topic is None or not str(topic).strip():
        return DEFAULT_TOPIC
    if not isinstance(topic, str):
        raise BadMove("Topic must be a short plain-text phrase.", status=400, code="invalid_topic")
    cleaned = " ".join(topic.strip().split())
    if TOPIC_PATTERN.fullmatch(cleaned) is None:
        raise BadMove(
            "Topic must be 2 to 40 characters using letters, numbers, spaces, &, ', or -.",
            status=400,
            code="invalid_topic",
        )
    words = set(_WORD_RE.findall(cleaned.lower()))
    if words & BLOCKED_TOPIC_WORDS:
        raise BadMove(
            "Topic cannot contain prompt-control or answer-key words.",
            status=400,
            code="blocked_topic",
        )
    return cleaned


def shuffled(question: Question, *, rng: random.Random | None = None) -> Question:
    """Shuffle the four options while remapping the private correct index."""
    generator = rng or random.SystemRandom()
    indexed = list(enumerate(question.options))
    generator.shuffle(indexed)
    new_options = [text for _, text in indexed]
    new_correct = next(
        new_idx for new_idx, (orig_idx, _) in enumerate(indexed) if orig_idx == question.correct
    )
    return Question(
        question=question.question,
        options=new_options,
        correct=new_correct,
    )


def question_words(question: str) -> set[str]:
    """Extract meaningful words, ignoring a practice-mode topic label."""
    plain = re.sub(r"^\[[^\]]+\]\s*", "", question)
    words = _QUESTION_WORD_RE.findall(unicodedata.normalize("NFKC", plain).casefold())
    return set(words) - _QUESTION_FILLER


def question_is_repeat(question: str, previous: tuple[str, ...]) -> bool:
    """Reject the same prompt and close rewordings that reuse almost all terms."""
    candidate = question_words(question)
    if not candidate:
        return True
    for earlier in previous:
        old = question_words(earlier)
        if candidate == old or (
            min(len(candidate), len(old)) >= 6 and len(candidate & old) / len(candidate | old) >= 0.85
        ):
            return True
    return False


def in_time(asked_at: float, now: float) -> bool:
    """Return True if an answer arrived within ANSWER_SECONDS plus GRACE_SECONDS."""
    elapsed = float(now) - float(asked_at)
    return 0.0 <= elapsed <= float(ANSWER_SECONDS + GRACE_SECONDS)


def score(
    scores: dict[str, int],
    correct: int,
    choices: dict[str, int | None],
) -> dict[str, int]:
    """Return an updated scoreboard awarding POINTS only for exact key matches."""
    updated = {name: int(val) for name, val in scores.items()}
    for participant, picked in choices.items():
        if participant not in updated:
            updated[participant] = 0
        if picked is not None and int(picked) == int(correct):
            updated[participant] += POINTS
    return updated
