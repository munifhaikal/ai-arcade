"""FastAPI service for Midnight Mansion (LangChain + LangGraph)."""

from __future__ import annotations

import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from mystery import games, llm, rules
from shared import budget, logs
from shared.arcade import from_gateway, gateway_model_scope, new_request_id


class AskRequest(BaseModel):
    suspect: str
    question: str
    run_id: str = ""
    run: int = 0


class SearchRequest(BaseModel):
    room: str
    area: str | None = None
    run_id: str = ""
    run: int = 0


class FilesRequest(BaseModel):
    query: str
    run_id: str = ""
    run: int = 0


class AccuseRequest(BaseModel):
    suspect: str
    weapon: str


class ConfirmRequest(BaseModel):
    confirmed: bool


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


def create_app(*, data_dir: str | Path | None = None) -> FastAPI:
    """Create and configure the Midnight Mansion FastAPI application."""

    def _resolve_data_dir() -> Path:
        if data_dir is not None:
            return Path(data_dir)
        env_dir = os.environ.get("MYSTERY_DATA_DIR", "").strip()
        if env_dir:
            return Path(env_dir)
        return Path(__file__).resolve().parent / "runtime_data"

    def _ensure_manager(application: FastAPI) -> games.GameManager:
        mgr = getattr(application.state, "manager", None)
        if mgr is None:
            mgr = games.GameManager(_resolve_data_dir())
            application.state.manager = mgr
        return mgr

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        _ensure_manager(application)
        try:
            yield
        finally:
            mgr = getattr(application.state, "manager", None)
            if mgr is not None:
                mgr.close()
                application.state.manager = None

    application = FastAPI(title="AI Arcade - Midnight Mansion", lifespan=lifespan)
    application.state.manager = None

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
                service="mystery",
                request_id=req_id,
                player_id=getattr(request.state, "player_game_id", ""),
                game="mystery",
                outcome=outcome,
                method=request.method,
                path=request.url.path,
                status_code=status,
                latency_ms=latency_ms,
            )
        return response

    @application.exception_handler(rules.BadAction)
    async def bad_action_handler(request: Request, exc: rules.BadAction):
        req_id = getattr(request.state, "request_id", new_request_id())
        if os.environ.get("ARCADE_SILENCE_LOGS", "").strip() != "1":
            logs.log_event(
                "input_rejected",
                level="WARNING",
                service="mystery",
                request_id=req_id,
                player_id=getattr(request.state, "player_game_id", ""),
                game="mystery",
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
                service="mystery",
                request_id=req_id,
                player_id=getattr(request.state, "player_game_id", ""),
                game="mystery",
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
            content=_error_body("internal_error", "An unexpected mystery service error occurred.", req_id),
            headers={"X-Request-ID": req_id, "Cache-Control": "no-store"},
        )

    def get_manager(request: Request) -> games.GameManager:
        return _ensure_manager(request.app)

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "mystery"}

    @application.post("/games")
    def create_game_route(
        player_id: str = Depends(from_gateway),
        mgr: games.GameManager = Depends(get_manager),
    ):
        return mgr.create_game(player_id)

    @application.get("/games/{game_id}")
    def get_game_route(
        game_id: str,
        player_id: str = Depends(from_gateway),
        mgr: games.GameManager = Depends(get_manager),
    ):
        return mgr.get_game(player_id, game_id)

    @application.post("/games/{game_id}/ask")
    def ask_route(
        game_id: str,
        body: AskRequest,
        request: Request,
        player_id: str = Depends(from_gateway),
        mgr: games.GameManager = Depends(get_manager),
    ):
        req_id = getattr(request.state, "request_id", "")
        accept = request.headers.get("accept", "").lower()
        if "text/event-stream" in accept:
            stream_iter = mgr.stream_ask(
                player_id,
                game_id,
                body.suspect,
                body.question,
                request_id=req_id,
                run_id=body.run_id,
                run=body.run,
            )

            def _sse_lines():
                for event_name, payload in stream_iter:
                    yield f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"

            return StreamingResponse(_sse_lines(), media_type="text/event-stream")

        return mgr.ask(
            player_id,
            game_id,
            body.suspect,
            body.question,
            request_id=req_id,
            run_id=body.run_id,
            run=body.run,
        )

    @application.post("/games/{game_id}/search")
    def search_route(
        game_id: str,
        body: SearchRequest,
        request: Request,
        player_id: str = Depends(from_gateway),
        mgr: games.GameManager = Depends(get_manager),
    ):
        req_id = getattr(request.state, "request_id", "")
        return mgr.search_room(
            player_id,
            game_id,
            body.room,
            area=body.area,
            request_id=req_id,
            run_id=body.run_id,
            run=body.run,
        )

    @application.post("/games/{game_id}/files")
    def files_route(
        game_id: str,
        body: FilesRequest,
        request: Request,
        player_id: str = Depends(from_gateway),
        mgr: games.GameManager = Depends(get_manager),
    ):
        req_id = getattr(request.state, "request_id", "")
        return mgr.consult_files(
            player_id,
            game_id,
            body.query,
            request_id=req_id,
            run_id=body.run_id,
            run=body.run,
        )

    @application.post("/games/{game_id}/accuse")
    def accuse_route(
        game_id: str,
        body: AccuseRequest,
        player_id: str = Depends(from_gateway),
        mgr: games.GameManager = Depends(get_manager),
    ):
        return mgr.accuse(player_id, game_id, body.suspect, body.weapon)

    @application.post("/games/{game_id}/confirm")
    def confirm_route(
        game_id: str,
        body: ConfirmRequest,
        player_id: str = Depends(from_gateway),
        mgr: games.GameManager = Depends(get_manager),
    ):
        return mgr.confirm(player_id, game_id, body.confirmed)

    return application


app = create_app()
