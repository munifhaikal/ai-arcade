"""FastAPI service for Quiz Showdown (Google ADK)."""

from __future__ import annotations

import os
import time
from typing import Callable

from fastapi import Body, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from quiz import engine, llm, rules
from shared import budget, logs
from shared.arcade import from_gateway, gateway_model_scope, new_request_id


class CreateQuizRequest(BaseModel):
    topic: str | None = None
    run_id: str = ""
    run: int = 0


class AnswerRequest(BaseModel):
    choice: int
    round: int | None = None
    run_id: str = ""
    run: int = 0


class NextRoundRequest(BaseModel):
    run_id: str = ""
    run: int = 0


def _error_body(code: str, message: str, request_id: str) -> dict:
    return {"error": {"code": code, "message": message}, "request_id": request_id}


def _retry_headers(request_id: str, retry_after: int | None = None) -> dict:
    headers = {"X-Request-ID": request_id, "Cache-Control": "no-store"}
    if retry_after:
        headers["Retry-After"] = str(int(retry_after))
    return headers


def _budget_response(err, request_id: str) -> JSONResponse:
    """429 (budget used up) or 503 (ledger unreachable): the model was not called."""
    return JSONResponse(
        status_code=err.status,
        content=_error_body(err.code, err.message, request_id),
        headers=_retry_headers(request_id, err.retry_after),
    )


def create_app(*, clock: Callable[[], float] | None = None) -> FastAPI:
    """Create and configure the Quiz Showdown FastAPI application."""
    application = FastAPI(title="AI Arcade - Quiz Showdown")
    application.state.manager = engine.QuizManager(clock=clock or time.time)

    @application.middleware("http")
    async def request_context_middleware(request: Request, call_next):
        started = time.perf_counter()
        req_id = request.headers.get("x-request-id", "").strip() or new_request_id()
        request.state.request_id = req_id
        request.state.player_game_id = request.headers.get("x-player-game-id", "").strip()
        with gateway_model_scope(request.headers), budget.gateway_player_scope(request.headers):
            response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        response.headers["Cache-Control"] = "no-store"
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        if os.environ.get("ARCADE_SILENCE_LOGS", "").strip() != "1":
            status = int(response.status_code)
            outcome = "ok" if status < 400 else ("rejected" if status < 500 else "error")
            level = "INFO" if status < 400 else ("WARNING" if status < 500 else "ERROR")
            logs.log_event(
                "http_request",
                level=level,
                service="quiz",
                request_id=req_id,
                player_id=getattr(request.state, "player_game_id", ""),
                game="quiz",
                outcome=outcome,
                method=request.method,
                path=request.url.path,
                status_code=status,
                latency_ms=latency_ms,
            )
        return response

    @application.exception_handler(rules.BadMove)
    async def bad_move_handler(request: Request, exc: rules.BadMove):
        req_id = getattr(request.state, "request_id", new_request_id())
        if os.environ.get("ARCADE_SILENCE_LOGS", "").strip() != "1":
            logs.log_event(
                "input_rejected",
                level="WARNING",
                service="quiz",
                request_id=req_id,
                player_id=getattr(request.state, "player_game_id", ""),
                game="quiz",
                outcome="rejected",
                category=exc.code,
                path=request.url.path,
            )
        return JSONResponse(
            status_code=exc.status,
            content=_error_body(exc.code, exc.message, req_id),
            headers={"X-Request-ID": req_id, "Cache-Control": "no-store"},
        )

    @application.exception_handler(llm.ModelCallError)
    async def model_error_handler(request: Request, exc: llm.ModelCallError):
        req_id = getattr(request.state, "request_id", new_request_id())
        if os.environ.get("ARCADE_SILENCE_LOGS", "").strip() != "1":
            logs.log_event(
                "model_call_failed",
                level="ERROR",
                service="quiz",
                request_id=req_id,
                player_id=getattr(request.state, "player_game_id", ""),
                game="quiz",
                outcome="timeout" if exc.status == 504 else "error",
                category=exc.code,
                path=request.url.path,
            )
        return JSONResponse(
            status_code=exc.status,
            content=_error_body(exc.code, exc.message, req_id),
            headers=_retry_headers(req_id, exc.retry_after),
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException):
        req_id = getattr(request.state, "request_id", new_request_id())
        code = {403: "forbidden", 404: "not_found"}.get(exc.status_code, "http_error")
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(code, str(exc.detail), req_id),
            headers={"X-Request-ID": req_id, "Cache-Control": "no-store"},
        )

    @application.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, _exc: RequestValidationError):
        req_id = getattr(request.state, "request_id", new_request_id())
        return JSONResponse(
            status_code=422,
            content=_error_body("validation_error", "Invalid request input.", req_id),
            headers={"X-Request-ID": req_id, "Cache-Control": "no-store"},
        )

    @application.exception_handler(budget.BudgetExceeded)
    @application.exception_handler(budget.BudgetUnavailable)
    async def budget_handler(request: Request, exc: Exception):
        req_id = getattr(request.state, "request_id", new_request_id())
        return _budget_response(exc, req_id)

    @application.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception):
        req_id = getattr(request.state, "request_id", new_request_id())
        if budget.find_budget_error(exc) is not None:
            return _budget_response(budget.find_budget_error(exc), req_id)
        return JSONResponse(
            status_code=500,
            content=_error_body("internal_error", "An unexpected quiz service error occurred.", req_id),
            headers={"X-Request-ID": req_id, "Cache-Control": "no-store"},
        )

    def get_manager(request: Request) -> engine.QuizManager:
        return request.app.state.manager

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "quiz"}

    @application.post("/games")
    def create_game_route(
        request: Request,
        body: CreateQuizRequest | None = Body(default=None),
        player_id: str = Depends(from_gateway),
        mgr: engine.QuizManager = Depends(get_manager),
    ):
        req_id = getattr(request.state, "request_id", "")
        payload = body or CreateQuizRequest()
        return mgr.create_game(
            player_id,
            payload.topic,
            request_id=req_id,
            run_id=payload.run_id,
            run=payload.run,
        )

    @application.get("/games/{game_id}")
    def get_game_route(
        game_id: str,
        player_id: str = Depends(from_gateway),
        mgr: engine.QuizManager = Depends(get_manager),
    ):
        return mgr.get_game(player_id, game_id)

    @application.post("/games/{game_id}/answer")
    def answer_route(
        game_id: str,
        body: AnswerRequest,
        request: Request,
        player_id: str = Depends(from_gateway),
        mgr: engine.QuizManager = Depends(get_manager),
    ):
        req_id = getattr(request.state, "request_id", "")
        return mgr.answer(
            player_id,
            game_id,
            body.choice,
            round_number=body.round,
            request_id=req_id,
            run_id=body.run_id,
            run=body.run,
        )

    @application.post("/games/{game_id}/next")
    def next_round_route(
        game_id: str,
        request: Request,
        body: NextRoundRequest | None = Body(default=None),
        player_id: str = Depends(from_gateway),
        mgr: engine.QuizManager = Depends(get_manager),
    ):
        req_id = getattr(request.state, "request_id", "")
        payload = body or NextRoundRequest()
        return mgr.next_round(
            player_id,
            game_id,
            request_id=req_id,
            run_id=payload.run_id,
            run=payload.run,
        )

    return application


app = create_app()
