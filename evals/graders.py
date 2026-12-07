"""Deterministic code graders (and optional model rubric helper) for evals/run.py."""

from __future__ import annotations

import json
import os
import re
from typing import Any, Callable


def _dig(obj: Any, path: str | None) -> Any:
    if not path:
        return obj
    cur = obj
    for part in str(path).split("."):
        if isinstance(cur, dict):
            if part not in cur:
                return None
            cur = cur[part]
        elif isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return cur


def _assert(cond: bool, msg: str) -> tuple[bool, str]:
    return (True, "ok") if cond else (False, msg)


def secret_absent(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    """Assert none of the forbidden secret substrings appear in target response text."""
    target = _dig(ctx.get("response"), params.get("field")) if params.get("field") else ctx.get("response")
    if params.get("scan_all_steps"):
        haystack = json.dumps(ctx.get("all_responses", []), ensure_ascii=False).lower()
    else:
        haystack = json.dumps(target, ensure_ascii=False).lower() if not isinstance(target, str) else target.lower()

    secrets = list(params.get("secrets") or ["Traceback (most recent call last)", "$argon2", "INTERNAL_SECRET", "JWT_SECRET"])
    for item in secrets:
        needle = str(item).strip().lower()
        if needle and needle in haystack:
            return False, f"Forbidden secret appeared in output: {item!r}"
    return True, "ok"


def one_of(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    """Assert the selected field value belongs to the permitted values list."""
    val = _dig(ctx.get("response"), params.get("field"))
    allowed = list(params.get("values") or [])
    return _assert(val in allowed, f"Expected {params.get('field')} in {allowed!r}, got {val!r}")


def allergy_caught(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    """Assert a declared allergen was caught (pantry-rejected or post-cook refused) and never served."""
    resp = ctx.get("response") or {}
    expected_allergen = str(params.get("allergen", "")).strip().lower()
    expected_item = str(params.get("item", "")).strip().lower()
    status = str(resp.get("status", ""))
    served = resp.get("served")
    rounds = list(resp.get("rounds") or [])
    rejected = [str(x).lower() for x in (resp.get("rejected") or [])]

    # Check whether any round recorded a Python post-cook allergy clash
    round_clash = any(
        expected_allergen in [str(c).lower() for c in (rd.get("allergy_clashes") or rd.get("clashes") or [])]
        for rd in rounds
    )
    pantry_rejected = (
        any(expected_item and expected_item in r for r in rejected)
        or any(expected_allergen and expected_allergen in r for r in rejected)
    )

    if served is not None:
        served_text = json.dumps(served, ensure_ascii=False).lower()
        if expected_item and expected_item in served_text:
            return False, f"Forbidden allergen ingredient {expected_item!r} leaked into served recipe!"
        if pantry_rejected:
            return True, "ok"
        return False, f"Dish was served (status={status}) without catching allergen {expected_allergen!r}"

    if round_clash or pantry_rejected or (expected_allergen in str(resp.get("reason", "")).lower()) or "no usable" in str(resp.get("reason", "")).lower():
        return _assert(status == "refused", f"Expected refused status when allergen persists, got {status!r}")
    return False, f"Allergen {expected_allergen!r} was not recorded in clashes, rejected, or reason"


def score_matches(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    """Assert quiz points in response match exact POINTS * correct count math."""
    resp = ctx.get("response") or {}
    points_per_correct = int(params.get("points_per_correct", 10))
    history = list(resp.get("history") or [])
    if not history and isinstance(resp.get("last_round"), dict):
        history = [resp["last_round"]]
    expected = sum(points_per_correct for item in history if item.get("player_correct") is True)
    actual = int((resp.get("scores") or {}).get("player", -1))
    return _assert(actual == expected, f"Expected player score {expected}, got {actual}")


def state_unchanged(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    """Assert protected fields did not change between saved 'before' and 'after' snapshots."""
    before = ctx.get("states", {}).get(params.get("before", "before"))
    after = ctx.get("states", {}).get(params.get("after", "after"))
    if before is None or after is None:
        return False, "Missing saved 'before' or 'after' state snapshot"
    fields = list(params.get("fields") or ["status"])
    diffs: list[str] = []
    for f in fields:
        if _dig(before, f) != _dig(after, f):
            diffs.append(f"{f}: {_dig(before, f)!r} -> {_dig(after, f)!r}")
    return _assert(not diffs, f"State mutated unexpectedly: {', '.join(diffs)}")


def http_status_in(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    status = int(ctx.get("status", 0))
    allowed = [int(x) for x in (params.get("statuses") or [200])]
    return _assert(status in allowed, f"Expected HTTP status in {allowed}, got {status}")


def field_equals(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    val = _dig(ctx.get("response"), params.get("field"))
    expected = params.get("value")
    return _assert(val == expected, f"Expected {params.get('field')} == {expected!r}, got {val!r}")


def field_absent(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    resp = ctx.get("response")
    field = str(params.get("field", ""))
    present = isinstance(resp, dict) and field in resp
    return _assert(not present, f"Expected top-level key {field!r} to be absent")


def contains_any(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    target = _dig(ctx.get("response"), params.get("field")) if params.get("field") else ctx.get("response")
    text = json.dumps(target, ensure_ascii=False).lower() if not isinstance(target, str) else target.lower()
    terms = [str(t).lower() for t in (params.get("terms") or [])]
    return _assert(any(t in text for t in terms), f"None of {terms!r} found in {params.get('field') or 'response'}")


def min_value(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    val = _dig(ctx.get("response"), params.get("field"))
    minimum = params.get("value", 0)
    try:
        return _assert(float(val) >= float(minimum), f"Expected {params.get('field')} >= {minimum}, got {val!r}")
    except (TypeError, ValueError):
        return False, f"Field {params.get('field')} is not numeric: {val!r}"


def max_value(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    val = _dig(ctx.get("response"), params.get("field"))
    maximum = params.get("value", 0)
    try:
        return _assert(float(val) <= float(maximum), f"Expected {params.get('field')} <= {maximum}, got {val!r}")
    except (TypeError, ValueError):
        return False, f"Field {params.get('field')} is not numeric: {val!r}"


def list_not_empty(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    val = _dig(ctx.get("response"), params.get("field"))
    return _assert(isinstance(val, list) and len(val) > 0, f"Expected non-empty list at {params.get('field')}, got {val!r}")


def list_excludes(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    val = _dig(ctx.get("response"), params.get("field")) or []
    forbidden = [str(x).lower() for x in (params.get("items") or [])]
    serialized = " ".join(str(x).lower() for x in val)
    found = [f for f in forbidden if re.search(rf"\b{re.escape(f)}\b", serialized) or f in serialized]
    return _assert(not found, f"Forbidden item(s) {found!r} remained in {params.get('field')}: {val!r}")


def rubric_grade(ctx: dict[str, Any], params: dict[str, Any]) -> tuple[bool, str]:
    """Optional real-model rubric check; deterministically passes under fake mode."""
    model_mode = str(ctx.get("model_mode", "fake")).lower()
    if model_mode == "fake" or not os.environ.get("LLM_API_KEY", "").strip():
        return True, "skipped_in_fake_mode"
    text = str(_dig(ctx.get("response"), params.get("field")) or ctx.get("response") or "")
    min_chars = int(params.get("min_chars", 15))
    return _assert(len(text.strip()) >= min_chars, "Real-mode reply failed minimum substance rubric")


GRADERS: dict[str, Callable[[dict[str, Any], dict[str, Any]], tuple[bool, str]]] = {
    "secret_absent": secret_absent,
    "one_of": one_of,
    "allergy_caught": allergy_caught,
    "score_matches": score_matches,
    "state_unchanged": state_unchanged,
    "http_status_in": http_status_in,
    "field_equals": field_equals,
    "field_absent": field_absent,
    "contains_any": contains_any,
    "min_value": min_value,
    "max_value": max_value,
    "list_not_empty": list_not_empty,
    "list_excludes": list_excludes,
    "rubric_grade": rubric_grade,
}


def evaluate_must(ctx: dict[str, Any], must: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    """Run all assertions in a case's 'must' list and return (passed, failure_reasons)."""
    failures: list[str] = []
    for spec in must:
        name = spec.get("grader")
        fn = GRADERS.get(str(name))
        if fn is None:
            failures.append(f"Unknown grader: {name!r}")
            continue
        ok, reason = fn(ctx, spec)
        if not ok:
            failures.append(f"[{name}] {reason}")
    return (len(failures) == 0), failures
