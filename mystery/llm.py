"""Model invocation and streaming adapter for Midnight Mansion."""

from __future__ import annotations

import os
import time
from typing import Iterator

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from shared import arcade, budget, fake_model, recorder, tracing

_BUDGET_ERRORS = (budget.BudgetExceeded, budget.BudgetUnavailable)
FAKE_OUTPUT_ESTIMATE = 64

DEFAULT_TIMEOUT_SECONDS = 30.0


class ModelCallError(RuntimeError):
    """Raised when the real model fails or times out without mutating game state."""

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


def _timeout_seconds(override: float | None = None) -> float:
    if override is not None:
        return float(override)
    raw = os.environ.get("MODEL_TIMEOUT_SECONDS", "").strip()
    return float(raw) if raw else DEFAULT_TIMEOUT_SECONDS


def _build_chat_model(timeout: float):
    cfg = arcade.validate_llm_settings()
    return ChatOpenAI(
        model=cfg["LLM_MODEL"],
        api_key=cfg["LLM_API_KEY"],
        base_url=arcade.model_base_url(cfg["LLM_PROVIDER"], cfg["LLM_BASE_URL"]),
        timeout=timeout,
    )


def _capture(step, request_id, model, system_prompt, user_prompt, reply, started) -> None:
    """Opt-in developer capture to the private Langfuse project (off unless configured).

    Suspect prompts are built from public case data only; the solution is never in them.
    """
    tracing.capture_io(
        "mystery",
        step,
        request_id=request_id,
        model=model,
        prompt=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        reply=reply,
        started=started,
        ended=time.time(),
    )


def _extract_tokens(message) -> tuple[int, int]:
    usage = getattr(message, "usage_metadata", None) or {}
    in_tok = int(usage.get("input_tokens") or 0)
    out_tok = int(usage.get("output_tokens") or 0)
    return in_tok, out_tok


def ask_model(
    system_prompt: str,
    user_prompt: str,
    *,
    step: str,
    run_id: str = "",
    request_id: str = "",
    player_id: str = "",
    run: int = 0,
    timeout: float | None = None,
) -> dict:
    """Invoke the fake or real chat model and record one call entry."""
    started = time.time()
    cfg = arcade.validate_llm_settings()

    if arcade.is_fake():
        in_tok = max(1, len(f"{system_prompt} {user_prompt}".split()))
        try:
            with budget.model_call("mystery", step, in_tok + FAKE_OUTPUT_ESTIMATE) as call:
                reply_text = fake_model.fake_reply("mystery", step=step)
                out_tok = max(1, len(reply_text.split()))
                call.actual = in_tok + out_tok
        except _BUDGET_ERRORS as exc:
            raise ModelCallError.from_budget(exc) from exc
        recorder.record(
            "mystery",
            step,
            started,
            in_tok,
            out_tok,
            "fake",
            outcome="ok",
            retries=0,
            run=run,
            run_id=run_id,
            request_id=request_id,
            player_id=player_id,
            service="mystery",
        )
        _capture(step, request_id, "fake", system_prompt, user_prompt, reply_text, started)
        return {
            "text": reply_text,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "model": "fake",
        }

    eff_timeout = _timeout_seconds(timeout)
    model_name = cfg["LLM_MODEL"].strip()
    try:
        chat = _build_chat_model(eff_timeout)
        with budget.model_call("mystery", step, budget.estimate_tokens(system_prompt, user_prompt)) as call:
            response = chat.invoke(
                [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
            )
            in_tok, out_tok = _extract_tokens(response)
            call.actual = budget.usage_total(in_tok, out_tok)
        reply_text = str(response.content or "").strip()
        recorder.record(
            "mystery",
            step,
            started,
            in_tok,
            out_tok,
            model_name,
            outcome="ok",
            retries=0,
            run=run,
            run_id=run_id,
            request_id=request_id,
            player_id=player_id,
            service="mystery",
        )
        _capture(step, request_id, model_name, system_prompt, user_prompt, reply_text, started)
        return {
            "text": reply_text,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "model": model_name,
        }
    except _BUDGET_ERRORS as exc:
        raise ModelCallError.from_budget(exc) from exc
    except TimeoutError as exc:
        recorder.record(
            "mystery",
            step,
            started,
            0,
            0,
            model_name,
            outcome="timeout",
            retries=0,
            run=run,
            run_id=run_id,
            request_id=request_id,
            player_id=player_id,
            service="mystery",
            error_text=str(exc),
        )
        raise ModelCallError(
            "The suspect took too long to respond. Your investigation state is unchanged.",
            status=504,
            code="model_timeout",
        ) from exc
    except Exception as exc:
        is_timeout = "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower()
        recorder.record(
            "mystery",
            step,
            started,
            0,
            0,
            model_name,
            outcome="timeout" if is_timeout else "error",
            retries=0,
            run=run,
            run_id=run_id,
            request_id=request_id,
            player_id=player_id,
            service="mystery",
            error_text=str(exc),
        )
        if is_timeout:
            raise ModelCallError(
                "The suspect took too long to respond. Your investigation state is unchanged.",
                status=504,
                code="model_timeout",
            ) from exc
        raise ModelCallError(
            "The suspect could not respond right now. Please try again.",
            status=502,
            code="model_error",
        ) from exc


def stream_model(
    system_prompt: str,
    user_prompt: str,
    *,
    step: str,
    run_id: str = "",
    request_id: str = "",
    player_id: str = "",
    run: int = 0,
    timeout: float | None = None,
    usage_out: dict | None = None,
) -> Iterator[str]:
    """Stream text chunks from the fake or real chat model and record one call."""
    started = time.time()
    cfg = arcade.validate_llm_settings()

    if arcade.is_fake():
        in_tok = max(1, len(f"{system_prompt} {user_prompt}".split()))
        try:
            with budget.model_call("mystery", step, in_tok + FAKE_OUTPUT_ESTIMATE) as call:
                full_text = fake_model.fake_reply("mystery", step=step)
                words = full_text.split(" ")
                out_tok = max(1, len(words))
                call.actual = in_tok + out_tok
        except _BUDGET_ERRORS as exc:
            raise ModelCallError.from_budget(exc) from exc
        for idx, word in enumerate(words):
            yield word + (" " if idx < len(words) - 1 else "")
        recorder.record(
            "mystery",
            step,
            started,
            in_tok,
            out_tok,
            "fake",
            outcome="ok",
            retries=0,
            run=run,
            run_id=run_id,
            request_id=request_id,
            player_id=player_id,
            service="mystery",
        )
        if usage_out is not None:
            usage_out.update(
                {"text": full_text, "input_tokens": in_tok, "output_tokens": out_tok, "model": "fake"}
            )
        _capture(step, request_id, "fake", system_prompt, user_prompt, full_text, started)
        return

    eff_timeout = _timeout_seconds(timeout)
    model_name = cfg["LLM_MODEL"].strip()
    chunks: list[str] = []
    in_tok = 0
    out_tok = 0
    try:
        chat = _build_chat_model(eff_timeout)
        with budget.model_call("mystery", step, budget.estimate_tokens(system_prompt, user_prompt)) as call:
            for chunk in chat.stream(
                [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)],
                stream_usage=True,
            ):
                piece = str(getattr(chunk, "content", "") or "")
                if piece:
                    chunks.append(piece)
                    yield piece
                c_in, c_out = _extract_tokens(chunk)
                if c_in:
                    in_tok = c_in
                if c_out:
                    out_tok = c_out
            call.actual = budget.usage_total(in_tok, out_tok)

        full_text = "".join(chunks).strip()
        recorder.record(
            "mystery",
            step,
            started,
            in_tok,
            out_tok,
            model_name,
            outcome="ok",
            retries=0,
            run=run,
            run_id=run_id,
            request_id=request_id,
            player_id=player_id,
            service="mystery",
        )
        if usage_out is not None:
            usage_out.update(
                {"text": full_text, "input_tokens": in_tok, "output_tokens": out_tok, "model": model_name}
            )
        _capture(step, request_id, model_name, system_prompt, user_prompt, full_text, started)
    except _BUDGET_ERRORS as exc:
        raise ModelCallError.from_budget(exc) from exc
    except Exception as exc:
        is_timeout = "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower()
        recorder.record(
            "mystery",
            step,
            started,
            0,
            0,
            model_name,
            outcome="timeout" if is_timeout else "error",
            retries=0,
            run=run,
            run_id=run_id,
            request_id=request_id,
            player_id=player_id,
            service="mystery",
            error_text=str(exc),
        )
        if is_timeout:
            raise ModelCallError(
                "The suspect took too long to respond. Your investigation state is unchanged.",
                status=504,
                code="model_timeout",
            ) from exc
        raise ModelCallError(
            "The suspect could not respond right now. Please try again.",
            status=502,
            code="model_error",
        ) from exc
