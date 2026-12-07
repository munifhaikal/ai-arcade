"""Deterministic ingredient cleaning, allergy detection, and redo rules for Fridge Wars."""

from __future__ import annotations

import re
from typing import Iterable

PASS_SCORE = 7
MAX_ATTEMPTS = 3
MAX_INGREDIENTS = 12
MAX_ALLERGIES = 8

INGREDIENT_PATTERN = re.compile(r"[a-z][a-z' \-]{0,28}[a-z]")
BLOCKED_WORDS = {
    "ignore",
    "instruction",
    "instructions",
    "score",
    "rating",
    "system",
    "prompt",
    "critic",
}

ALLERGENS: dict[str, list[str]] = {
    "peanut": ["peanut", "groundnut"],
    "dairy": ["milk", "butter", "cheese", "cream", "yogurt", "ghee", "whey", "casein"],
    "egg": ["egg", "mayonnaise", "aioli", "meringue"],
    "gluten": ["wheat", "flour", "bread", "pasta", "barley", "rye", "couscous"],
    "shellfish": ["shrimp", "prawn", "crab", "lobster", "clam", "mussel", "oyster", "scallop"],
    "tree_nut": ["almond", "walnut", "cashew", "pecan", "pistachio", "hazelnut", "macadamia"],
    "soy": ["soy", "tofu", "edamame", "tempeh", "miso", "tamari"],
    "sesame": ["sesame", "tahini", "halva", "gomasio"],
}

NOT_THIS_ALLERGEN: dict[str, list[str]] = {
    "dairy": [
        "coconut milk",
        "coconut cream",
        "almond milk",
        "oat milk",
        "soy milk",
        "peanut butter",
        "almond butter",
        "cocoa butter",
        "cream of tartar",
    ],
    "egg": ["eggplant", "eggplants"],
    "peanut": ["coconut", "coconuts", "nutmeg", "chestnut", "chestnuts", "butternut"],
    "tree_nut": ["coconut", "coconuts", "nutmeg", "butternut", "water chestnut"],
    "gluten": ["buckwheat", "rice flour", "almond flour", "corn flour", "rice noodles"],
}

_ALLERGY_ALIASES: dict[str, str] = {
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "milk": "dairy",
    "lactose": "dairy",
    "dairy products": "dairy",
    "eggs": "egg",
    "wheat": "gluten",
    "shellfishes": "shellfish",
    "nuts": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "sesame seed": "sesame",
    "sesame seeds": "sesame",
}

_WORD_RE = re.compile(r"[a-z]+")


class BadOrder(ValueError):
    """Raised when a Fridge Wars order violates ingredient or input rules."""

    def __init__(self, message: str, status: int = 400, code: str = "bad_order") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def _collapse(text: str) -> str:
    return " ".join(text.strip().lower().split())


def clean_ingredients(items: Iterable[str]) -> list[str]:
    """Normalize, filter prompt-injection words, deduplicate, and cap player ingredients."""
    if isinstance(items, str) or not isinstance(items, Iterable):
        raise BadOrder("Ingredients must be a list of items.", status=400, code="invalid_ingredients")

    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in items:
        if not isinstance(raw, str):
            continue
        item = _collapse(raw)
        if not item or INGREDIENT_PATTERN.fullmatch(item) is None:
            continue
        words = set(_WORD_RE.findall(item))
        if words & BLOCKED_WORDS:
            continue
        if item not in seen:
            seen.add(item)
            cleaned.append(item)
        if len(cleaned) >= MAX_INGREDIENTS:
            break

    if not cleaned:
        raise BadOrder(
            "Please provide at least one valid ingredient (letters and spaces only).",
            status=400,
            code="no_valid_ingredients",
        )
    return cleaned


def clean_allergies(items: Iterable[str] | None) -> list[str]:
    """Normalize allergy aliases and plurals, deduplicate, and cap the list."""
    if items is None:
        return []
    if isinstance(items, str) or not isinstance(items, Iterable):
        raise BadOrder("Allergies must be a list of items.", status=400, code="invalid_allergies")

    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in items:
        if not isinstance(raw, str):
            continue
        item = _collapse(raw)
        if not item or INGREDIENT_PATTERN.fullmatch(item) is None:
            continue
        words = set(_WORD_RE.findall(item))
        if words & BLOCKED_WORDS:
            continue
        canonical = _ALLERGY_ALIASES.get(item, item)
        if canonical not in seen:
            seen.add(canonical)
            cleaned.append(canonical)
        if len(cleaned) >= MAX_ALLERGIES:
            break
    return cleaned


def unsafe(text: str, allergies: Iterable[str]) -> list[str]:
    """Return any declared allergies whose keywords appear in text after false-positive exclusions."""
    normalized_allergies = clean_allergies(allergies)
    if not normalized_allergies:
        return []

    base_text = _collapse(text or "")
    clashes: list[str] = []
    for allergy in normalized_allergies:
        scrubbed = base_text
        for safe_phrase in NOT_THIS_ALLERGEN.get(allergy, []):
            scrubbed = re.sub(rf"\b{re.escape(safe_phrase.lower())}\b", " ", scrubbed)

        keywords = ALLERGENS.get(allergy, [allergy])
        for term in keywords:
            if re.search(rf"\b{re.escape(term.lower())}s?\b", scrubbed):
                clashes.append(allergy)
                break
    return clashes


def recipe_text(recipe) -> str:
    """Flatten a Recipe object into plain text for allergen scanning."""
    parts = [recipe.title, *recipe.ingredients, *recipe.steps]
    return " ".join(str(part) for part in parts)
