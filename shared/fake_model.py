"""Deterministic practice model replies shared across all AI Arcade services."""

import json

FAKE_ANSWERS: dict[str, str] = {
    "mystery": (
        "I spent the entire evening cataloging books in the study, Detective. "
        "I heard a door slam around eleven, nothing more."
    ),
    "kitchen": json.dumps(
        {
            "title": "Lemon Garlic Chickpea Skillet",
            "ingredients": [
                "1 can chickpeas",
                "2 cloves garlic",
                "1 tbsp olive oil",
                "2 cups spinach",
                "1 lemon",
            ],
            "steps": [
                "Warm olive oil in a skillet over medium heat.",
                "Saute minced garlic for 1 minute.",
                "Fold in chickpeas and spinach until wilted.",
                "Finish with fresh lemon juice and serve warm.",
            ],
        }
    ),
    "quiz": json.dumps(
        {
            "choice": 1,
            "reason": "At sea level, pure water boils at 100 degrees Celsius.",
        }
    ),
}

FAKE_STEP_ANSWERS: dict[tuple[str, str], str] = {
    ("mystery", "interrogate"): FAKE_ANSWERS["mystery"],
    ("mystery", "search_room"): (
        "Dust motes drift over the mahogany desk while the grandfather clock ticks steadily."
    ),
    ("mystery", "consult_files"): (
        "According to police_notes.md, the conservatory lock showed no signs of forced entry."
    ),
    ("kitchen", "pantry"): json.dumps(
        {
            "usable": ["chickpeas", "garlic", "olive oil", "spinach", "lemon"],
            "rejected": [],
        }
    ),
    ("kitchen", "recipe"): FAKE_ANSWERS["kitchen"],
    ("kitchen", "nutrition"): json.dumps(
        {
            "calories_per_serving": 340,
            "tip": "Rinse canned chickpeas thoroughly to reduce sodium.",
        }
    ),
    ("kitchen", "verdict"): json.dumps(
        {
            "score": 8,
            "comment": "Bright lemon and garlic balance the earthy greens cleanly.",
            "improvement": "Toast cumin seeds in the oil before adding garlic for extra depth.",
        }
    ),
    ("quiz", "question"): json.dumps(
        {
            "question": "At standard sea-level pressure, at what temperature does pure water boil?",
            "options": [
                "90 degrees Celsius",
                "100 degrees Celsius",
                "110 degrees Celsius",
                "120 degrees Celsius",
            ],
            "correct": 1,
        }
    ),
    ("quiz", "fact_checker"): json.dumps(
        {
            "line": "Verified: pure water boils at 100 degrees Celsius at 1 atm."
        }
    ),
    ("quiz", "host"): json.dumps(
        {
            "line": "Classic science warmup on the board—lock in your answers!"
        }
    ),
    ("quiz", "rookie"): json.dumps(
        {
            "choice": 0,
            "reason": "I think water starts bubbling around 90 degrees.",
        }
    ),
    ("quiz", "professor"): json.dumps(
        {
            "choice": 1,
            "reason": "Standard boiling point at 1 atm is 100 degrees Celsius.",
        }
    ),
    ("quiz", "joker"): json.dumps(
        {
            "choice": 2,
            "reason": "Going with 110 because extra heat makes better tea.",
        }
    ),
}


def fake_reply(game: str, step: str | None = None) -> str:
    """Return a deterministic practice reply for a game or specific game step."""
    if step is not None and (game, step) in FAKE_STEP_ANSWERS:
        return FAKE_STEP_ANSWERS[(game, step)]
    if game in FAKE_ANSWERS:
        return FAKE_ANSWERS[game]
    raise KeyError(f"Unknown game for fake_reply: {game}")
