"""CrewAI LLM configuration and deterministic practice-mode step replies."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("CREWAI_TESTING", "true")

from crewai import LLM

import litellm

litellm.drop_params = True

from shared import arcade, budget, fake_model, recorder, tracing

_BUDGET_ERRORS = (budget.BudgetExceeded, budget.BudgetUnavailable)
FAKE_OUTPUT_ESTIMATE = 64
_provider_completion = litellm.completion


@dataclass
class CrewCallLog:
    """Per-call recording context for one CrewAI kickoff attempt.

    CrewAI only reports token usage per crew, so `crew.run` opens this log and the completion wrapper
    below records one recorder row per real provider call, named after the agent that made it.
    """

    steps_by_role: dict[str, str]
    fallback_step: str
    model: str
    attempt: int = 0
    run: int = 0
    run_id: str = ""
    request_id: str = ""
    player_id: str = ""
    calls: int = 0
    failures: int = 0

    def step_for(self, messages: object) -> str:
        """Match the CrewAI role-playing system prompt ("You are {role}.") to the task's step name."""
        text = ""
        if isinstance(messages, list):
            text = " ".join(
                str(m.get("content", "")) for m in messages if isinstance(m, dict) and m.get("role") == "system"
            )
        for role, step in self.steps_by_role.items():
            if f"You are {role}." in text:
                return step
        return self.fallback_step

    def record(self, step: str, started: float, in_tok: int, out_tok: int, outcome: str, error_text: str = "") -> None:
        self.calls += 1
        if outcome != "ok":
            self.failures += 1
        recorder.record(
            "kitchen", step, started, in_tok, out_tok, self.model,
            outcome=outcome, retries=self.attempt, run=self.run, run_id=self.run_id,
            request_id=self.request_id, player_id=self.player_id, service="kitchen", error_text=error_text,
        )


_crew_log: ContextVar[CrewCallLog | None] = ContextVar("kitchen_crew_call_log", default=None)


@contextmanager
def crew_call_log(log: CrewCallLog) -> Iterator[CrewCallLog]:
    token = _crew_log.set(log)
    try:
        yield log
    finally:
        _crew_log.reset(token)


def _budgeted_completion(*args, **kwargs):
    """Every CrewAI provider call (each agent step, retry and converter call) passes through here.

    CrewAI calls `litellm.completion(**params)` through the module at call time, so wrapping it is the
    single point that sees each real request. With a player bound, the call is reserved against the
    daily budget first; a refusal raises before the provider is contacted. Inside a crew run, each
    call is also recorded as its own benchmark row.
    """
    log = _crew_log.get()
    if not budget.current_player() and log is None:
        return _provider_completion(*args, **kwargs)
    messages = kwargs.get("messages", args[1] if len(args) > 1 else [])
    step = log.step_for(messages) if log else "crew"
    streaming = bool(kwargs.get("stream"))
    started = time.time()
    in_tok = out_tok = 0
    try:
        if budget.current_player():
            estimate = budget.estimate_tokens(
                json.dumps(messages, default=str),
                max_output=kwargs.get("max_tokens") or kwargs.get("max_completion_tokens"),
            )
            with budget.model_call("kitchen", step, estimate) as call:
                response = _provider_completion(*args, **kwargs)
                if not streaming:
                    usage = getattr(response, "usage", None)
                    in_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
                    out_tok = int(getattr(usage, "completion_tokens", 0) or 0)
                    call.actual = budget.usage_total(in_tok, out_tok)
                # A streamed response keeps the full estimate charged (CrewAI does not stream here).
        else:
            response = _provider_completion(*args, **kwargs)
            if not streaming:
                usage = getattr(response, "usage", None)
                in_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
                out_tok = int(getattr(usage, "completion_tokens", 0) or 0)
    except _BUDGET_ERRORS:
        raise  # Refused before the provider was called; crew.run records the refusal.
    except Exception as exc:
        if log is not None:
            is_timeout = "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower()
            log.record(step, started, 0, 0, "timeout" if is_timeout else "error", str(exc))
        raise
    if log is not None:
        log.record(step, started, in_tok, out_tok, "ok")
    if not streaming:
        try:
            reply = response.choices[0].message.content
        except (AttributeError, IndexError):
            reply = ""
        tracing.capture_io(
            "kitchen", step, request_id=budget.current_request_id(), model=str(kwargs.get("model", "")),
            prompt=messages, reply=reply, started=started, ended=time.time(),
        )
    return response


litellm.completion = _budgeted_completion

DEFAULT_TIMEOUT_SECONDS = 45.0

_RUBBISH_WORDS = {
    "shoe",
    "shoes",
    "brick",
    "bricks",
    "plastic",
    "battery",
    "batteries",
    "soap",
    "bleach",
    "rock",
    "rocks",
    "nail",
    "nails",
    "cardboard",
    "wood",
    "metal",
    "glass",
    "trash",
    "rubbish",
    "mud",
    "dirt",
}


class ModelCallError(RuntimeError):
    """Raised when a CrewAI model step fails or times out."""

    def __init__(
        self, message: str, status: int = 502, code: str = "model_error", retry_after: int | None = None
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.retry_after = retry_after

    @classmethod
    def from_budget(cls, err: budget.BudgetExceeded | budget.BudgetUnavailable) -> "ModelCallError":
        return cls(err.message, status=err.status, code=err.code, retry_after=err.retry_after)


def timeout_seconds(override: float | None = None) -> float:
    if override is not None:
        return float(override)
    raw = os.environ.get("MODEL_TIMEOUT_SECONDS", "").strip()
    return float(raw) if raw else DEFAULT_TIMEOUT_SECONDS


def get_llm() -> LLM | None:
    """Return CrewAI LLM instance for real mode, or None in deterministic fake mode."""
    cfg = arcade.validate_llm_settings()
    if arcade.is_fake():
        return None
    model_name = cfg["LLM_MODEL"].strip()
    return LLM(
        model=f"openai/{model_name.removeprefix('openai/')}",
        api_key=cfg["LLM_API_KEY"],
        base_url=arcade.model_base_url(cfg["LLM_PROVIDER"], cfg["LLM_BASE_URL"]),
        timeout=timeout_seconds(),
    )


def fake_step(
    step: str,
    *,
    ingredients: list[str] | None = None,
    allergies: list[str] | None = None,
    feedback: str = "",
    recipe: dict | None = None,
    run_id: str = "",
    request_id: str = "",
    player_id: str = "",
    run: int = 0,
    retries: int = 0,
) -> str:
    """Produce a deterministic fake JSON reply for a Fridge Wars step and record the call."""
    started = time.time()
    arcade.validate_llm_settings()
    in_tok = max(1, len(" ".join(ingredients or []).split()) + len(feedback.split()) + 12)
    try:
        with budget.model_call("kitchen", step, in_tok + FAKE_OUTPUT_ESTIMATE) as call:
            reply = _fake_reply(step, ingredients)
            call.actual = in_tok + max(1, len(reply.split()))
    except _BUDGET_ERRORS as exc:
        raise ModelCallError.from_budget(exc) from exc
    out_tok = max(1, len(reply.split()))
    recorder.record(
        "kitchen",
        step,
        started,
        in_tok,
        out_tok,
        "fake",
        outcome="ok",
        retries=retries,
        run=run,
        run_id=run_id,
        request_id=request_id,
        player_id=player_id,
        service="kitchen",
    )
    # Declared allergies are health data, so the practice capture records only the step inputs below.
    tracing.capture_io(
        "kitchen", step, request_id=request_id, model="fake",
        prompt={"step": step, "ingredients": list(ingredients or []), "feedback": feedback},
        reply=reply, started=started, ended=time.time(),
    )
    return reply


def _fake_reply(step: str, ingredients: list[str] | None) -> str:
    if step == "pantry":
        items = list(ingredients or [])
        usable: list[str] = []
        rejected: list[str] = []
        for item in items:
            words = set(item.lower().split())
            if words & _RUBBISH_WORDS:
                rejected.append(item)
            else:
                usable.append(item)
        reply = json.dumps({"usable": usable, "rejected": rejected})
    elif step == "recipe":
        items = list(ingredients or [])
        if items:
            lead = items[0].title()
            reply = json.dumps(
                {
                    "title": f"Skillet {lead} Medley",
                    "ingredients": [f"1 portion {item}" for item in items],
                    "steps": [
                        f"Prepare and chop {', '.join(items)}.",
                        "Saute aromatics in a warm skillet until fragrant.",
                        "Toss remaining ingredients together and cook for 6 minutes.",
                        "Season cleanly and plate hot.",
                    ],
                }
            )
        else:
            reply = fake_model.fake_reply("kitchen", step="recipe")
    elif step in ("nutrition", "verdict"):
        reply = fake_model.fake_reply("kitchen", step=step)
    else:
        reply = fake_model.fake_reply("kitchen")
    return reply
