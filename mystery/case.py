"""Public case loader and isolated Python verdict judge for Midnight Mansion."""

from __future__ import annotations

import json
import random
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
MAX_QUESTIONS = 12
MAX_QUESTION_LENGTH = 200

PUBLIC: dict = json.loads((DATA / "case.json").read_text(encoding="utf-8"))
SUSPECTS: dict[str, dict] = {s["id"]: s for s in PUBLIC["suspects"]}
ROOMS: dict[str, dict] = {r["id"]: r for r in PUBLIC["rooms"]}
WEAPONS: dict[str, dict] = {w["id"]: w for w in PUBLIC["weapons"]}

INVESTIGATION_ROOMS = {
    **ROOMS,
    "r5": {"id": "r5", "name": "Lounge", "clues": [{"id": "c7"}]},
    "r6": {"id": "r6", "name": "Bedroom", "clues": [{"id": "c8"}]},
}
AREAS = {
    "r1": {"main": "Main study", "desk": "Writing desk", "hearth": "Fireplace", "books": "Bookcase"},
    "r2": {"main": "Main conservatory", "garden": "Outside garden", "store": "Garden store", "water": "Water controls"},
    "r3": {"main": "Main gallery", "hall": "Hallway", "annex": "Second gallery", "seats": "Sitting area"},
    "r4": {"main": "Main pantry", "shelves": "Shelves", "cold": "Cold store", "counter": "Service counter"},
    "r5": {"main": "Main lounge", "hearth": "Fireplace", "drinks": "Drinks cabinet", "window": "Window alcove"},
    "r6": {"main": "Main bedroom", "bedside": "Bedside table", "wardrobe": "Wardrobe", "dressing": "Dressing table"},
}
EVIDENCE = {
    "c1": "A spilled porcelain chamomile teacup gives off a sharp, bitter herbal smell.",
    "c2": "A torn brass cufflink lies among the ashes of a burned envelope. The Study's silver letter opener is clean in its tray.",
    "c3": "A damp garden trowel has crushed purple foxglove petals on it.",
    "c4": "A mud-stained leather glove. Its owner is unknown.",
    "c5": "A forged provenance ledger has fresh corrections in ink.",
    "c6": "An empty glass vial marked ‘Digitalis extract’ is wrapped in a damp linen napkin.",
    "c7": "A gala program lists the toast on the evening's schedule. A heavy brass candlestick in the Lounge shows no sign of disturbance.",
    "c8": "A housekeeping checklist records that the Conservatory side door was in use during the gala. A silk bell-pull cord still hangs intact in the Bedroom.",
}
CLUE_ROOMS = {
    clue["id"]: room_id
    for room_id, room in INVESTIGATION_ROOMS.items()
    for clue in room["clues"]
}
WEAPONS_BY_CLUE = {"c2": "w1", "c6": "w2", "c7": "w3", "c8": "w4"}
WEAPONS_BY_RECORD = {
    ("police_notes.md", "Scene Inspection"): {"w1", "w3"},
    ("police_notes.md", "Laboratory Report"): {"w2"},
}


def discovered_weapons(clue_ids: list[str], history: list[dict]) -> list[str]:
    """List candidates identified by the player's evidence and case records."""
    found = {WEAPONS_BY_CLUE[cid] for cid in clue_ids if cid in WEAPONS_BY_CLUE}
    for entry in history:
        for reference in entry.get("file_references", []):
            key = (reference["source"], reference["heading"])
            found.update(WEAPONS_BY_RECORD.get(key, ()))
    return [weapon_id for weapon_id in WEAPONS if weapon_id in found]


def place_clues(game_id: str) -> dict[str, str]:
    """Assign clues to distinct areas in their authored rooms for this case."""
    rng = random.Random(game_id)
    placements = {}
    for room_id, room in INVESTIGATION_ROOMS.items():
        clues = room["clues"]
        selected = rng.sample(list(AREAS[room_id]), len(clues))
        placements.update({clue["id"]: area for clue, area in zip(clues, selected)})
    return placements


def public_case_view() -> dict:
    """Return the browser-safe case metadata without private suspect secrets or solution."""
    return {
        "title": PUBLIC["title"],
        "suspects": [
            {
                "id": s["id"],
                "name": s["name"],
                "role": s["role"],
                "alibi": s["alibi"],
            }
            for s in PUBLIC["suspects"]
        ],
        "rooms": [
            {"id": r["id"], "name": r["name"]}
            for r in PUBLIC["rooms"]
        ],
        "locations": [
            {
                "id": room_id,
                "name": room["name"],
                "areas": [{"id": area_id, "name": name} for area_id, name in AREAS[room_id].items()],
            }
            for room_id, room in INVESTIGATION_ROOMS.items()
        ],
        "weapons": [
            {"id": w["id"], "name": w["name"]}
            for w in PUBLIC["weapons"]
        ],
    }


def clue_texts(clue_ids: list[str]) -> list[str]:
    """Resolve discovered clue IDs into their clue text descriptions."""
    return [EVIDENCE[cid] for cid in clue_ids if cid in EVIDENCE]


def judge(suspect_id: str, weapon_id: str) -> bool:
    """Read solution.json directly and return True only if both suspect and weapon match."""
    solution = json.loads((DATA / "solution.json").read_text(encoding="utf-8"))
    return suspect_id == solution["killer"] and weapon_id == solution["weapon"]
