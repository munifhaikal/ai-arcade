"""FastAPI gateway application for accounts, JWT sessions, limits, and game proxying."""

from __future__ import annotations

import hmac
import json
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import Engine
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from gateway import accounts, config, limits, player_settings, proxy, results, security
from gateway.db import ModelPreference, User, create_db_engine, init_db, make_session_factory
from shared import logs
from shared.arcade import (
    SELECTABLE_PROVIDERS,
    configured_provider_models,
    model_base_url,
    new_request_id,
    setting,
)


class RegisterRequest(BaseModel):
    email: str
    username: str
    password: str
    password_again: str


class LoginRequest(BaseModel):
    email: str
    password: str


class ForgotRequest(BaseModel):
    email: str


class ResetRequest(BaseModel):
    code: str
    new_password: str
    password_again: str | None = None


class ChangeUsernameRequest(BaseModel):
    current_password: str
    username: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str
    password_again: str


class DeleteAccountRequest(BaseModel):
    current_password: str


class ModelPreferenceRequest(BaseModel):
    provider: Literal["default", "openai", "google"]


def _model_preferences(db: Session, user_id: int) -> dict:
    models = configured_provider_models()
    preference = db.get(ModelPreference, user_id) if models else None
    selected = preference.provider if preference and preference.provider in models else "default"
    default = setting("LLM_PROVIDER", "fake").lower()
    default_label = {
        **SELECTABLE_PROVIDERS,
        "gemini": SELECTABLE_PROVIDERS["google"],
        "fake": "Practice mode",
    }.get(default, "Custom provider")
    return {
        "provider": selected,
        "default_label": default_label,
        "options": [
            {"id": provider, "label": label, "model": models.get(provider, "")}
            for provider, label in SELECTABLE_PROVIDERS.items()
        ] if not player_settings.player_mode_enabled() else [],
    }


class ReserveBudgetRequest(BaseModel):
    player_id: str = Field(min_length=1, max_length=64)
    tokens: int = Field(ge=1, le=1_000_000)
    game: str = Field(default="", max_length=16)
    step: str = Field(default="", max_length=40)


class SettleBudgetRequest(BaseModel):
    player_id: str = Field(min_length=1, max_length=64)
    reservation_id: str = Field(min_length=1, max_length=80)
    actual_tokens: int = Field(ge=0, le=10_000_000)


class SetupTestKeyRequest(BaseModel):
    provider: str
    model: str = ""
    api_key: str = ""
    base_url: str = ""


class SetupSaveRequest(BaseModel):
    provider: str
    model: str = ""
    api_key: str = ""
    base_url: str = ""
    smtp_host: str = ""
    smtp_port: str = "587"
    smtp_user: str = ""
    smtp_pass: str = ""
    smtp_from: str = ""


def _error_code_for_status(status_code: int) -> str:
    return {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        409: "conflict",
        422: "validation_error",
        429: "rate_limited",
        503: "service_unavailable",
        504: "gateway_timeout",
    }.get(status_code, "http_error")


def _error_body(code: str, message: str, request_id: str) -> dict:
    return {"error": {"code": code, "message": message}, "request_id": request_id}


def create_app(
    *,
    engine: Engine | None = None,
    limiter: limits.RateLimiter | None = None,
    send_mail: Callable[[str, str], None] | None = None,
    clock: Callable[[], float] | None = None,
    proxy_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Create and configure the FastAPI gateway application."""

    def _clock_ts() -> float:
        return time.time() if clock is None else float(clock())

    def _clock_dt() -> datetime:
        return datetime.fromtimestamp(_clock_ts(), tz=timezone.utc)

    def _ensure_state(application: FastAPI) -> None:
        if getattr(application.state, "engine", None) is None:
            db_url = setting("DATABASE_URL")
            eng = create_db_engine(db_url)
            init_db(eng)
            application.state.engine = eng
            application.state.session_factory = make_session_factory(eng)
        if getattr(application.state, "limiter", None) is None:
            application.state.limiter = limits.build_limiter(clock=clock or time.time)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        _ensure_state(application)
        yield

    application = FastAPI(title="AI Arcade Gateway", lifespan=lifespan)
    application.state.engine = engine
    application.state.session_factory = make_session_factory(engine) if engine is not None else None
    if engine is not None:
        init_db(engine)
    application.state.limiter = limiter
    application.state.send_mail = send_mail
    application.state.proxy_transport = proxy_transport

    application.add_middleware(
        CORSMiddleware,
        allow_origins=config.allowed_origins(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type", "X-Request-ID"],
    )

    @application.middleware("http")
    async def request_context_middleware(request: Request, call_next):
        started = time.perf_counter()
        req_id = request.headers.get("x-request-id", "").strip() or new_request_id()
        request.state.request_id = req_id
        request.state.player_game_id = ""
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        path = request.url.path
        if (
            path == "/api/me"
            or path.startswith("/api/auth/")
            or path.startswith("/api/account/")
            or path.startswith("/api/setup/")
            or path.startswith("/api/games/")
            or path.startswith("/api/leaderboard/")
        ):
            response.headers["Cache-Control"] = "no-store"
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        if os.environ.get("ARCADE_SILENCE_LOGS", "").strip() != "1":
            status = int(response.status_code)
            outcome = "ok" if status < 400 else ("rejected" if status < 500 else "error")
            level = "INFO" if status < 400 else ("WARNING" if status < 500 else "ERROR")
            logs.log_event(
                "http_request",
                level=level,
                service="gateway",
                request_id=req_id,
                player_id=getattr(request.state, "player_game_id", ""),
                outcome=outcome,
                method=request.method,
                path=path,
                status_code=status,
                latency_ms=latency_ms,
            )
        return response

    @application.exception_handler(accounts.AccountError)
    async def account_error_handler(request: Request, exc: accounts.AccountError):
        req_id = getattr(request.state, "request_id", new_request_id())
        if os.environ.get("ARCADE_SILENCE_LOGS", "").strip() != "1":
            logs.log_event(
                "input_rejected",
                level="WARNING",
                service="gateway",
                request_id=req_id,
                player_id=getattr(request.state, "player_game_id", ""),
                outcome="rejected",
                category=exc.code,
                path=request.url.path,
            )
        return JSONResponse(
            status_code=exc.status,
            content=_error_body(exc.code, exc.message, req_id),
            headers={"X-Request-ID": req_id, "Cache-Control": "no-store"},
        )

    @application.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException):
        req_id = getattr(request.state, "request_id", new_request_id())
        if exc.status_code == 429 and os.environ.get("ARCADE_SILENCE_LOGS", "").strip() != "1":
            logs.log_event(
                "rate_limited",
                level="WARNING",
                service="gateway",
                request_id=req_id,
                player_id=getattr(request.state, "player_game_id", ""),
                outcome="rejected",
                category="rate_limited",
                path=request.url.path,
            )
        headers = dict(exc.headers or {})
        headers["X-Request-ID"] = req_id
        headers.setdefault("Cache-Control", "no-store")
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(_error_code_for_status(exc.status_code), str(exc.detail), req_id),
            headers=headers,
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, _exc: RequestValidationError):
        req_id = getattr(request.state, "request_id", new_request_id())
        if os.environ.get("ARCADE_SILENCE_LOGS", "").strip() != "1":
            logs.log_event(
                "input_rejected",
                level="WARNING",
                service="gateway",
                request_id=req_id,
                player_id=getattr(request.state, "player_game_id", ""),
                outcome="rejected",
                category="validation_error",
                path=request.url.path,
            )
        return JSONResponse(
            status_code=422,
            content=_error_body("validation_error", "Invalid request input.", req_id),
            headers={"X-Request-ID": req_id, "Cache-Control": "no-store"},
        )

    @application.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, _exc: Exception):
        req_id = getattr(request.state, "request_id", new_request_id())
        return JSONResponse(
            status_code=500,
            content=_error_body("internal_error", "An unexpected server error occurred.", req_id),
            headers={"X-Request-ID": req_id, "Cache-Control": "no-store"},
        )

    def get_db(request: Request):
        _ensure_state(request.app)
        db = request.app.state.session_factory()
        try:
            yield db
        finally:
            db.close()

    def get_limiter(request: Request) -> limits.RateLimiter:
        _ensure_state(request.app)
        return request.app.state.limiter

    def get_player(request: Request, db: Session = Depends(get_db)) -> User:
        user = security.current_player(request, db, now_fn=clock)
        request.state.player_game_id = user.game_id
        return user

    @application.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.post("/api/auth/register", status_code=201)
    def register_route(
        body: RegisterRequest,
        request: Request,
        response: Response,
        db: Session = Depends(get_db),
        active_limiter: limits.RateLimiter = Depends(get_limiter),
    ):
        ip = limits.client_ip(request)
        limits.take("register", ip, limiter=active_limiter)
        user = accounts.register(db, body.email, body.username, body.password, body.password_again)
        access = security.make_access_token(user, now_fn=clock)
        refresh = security.make_refresh_token(db, user, now_fn=clock)
        security.set_auth_cookies(response, access, refresh)
        return {"user": accounts.safe_user_profile(user)}

    @application.post("/api/auth/login")
    def login_route(
        body: LoginRequest,
        request: Request,
        response: Response,
        db: Session = Depends(get_db),
        active_limiter: limits.RateLimiter = Depends(get_limiter),
    ):
        ip = limits.client_ip(request)
        norm_email = (body.email or "").strip().lower()
        login_key = f"{ip}:{norm_email}"
        allowed, wait = limits.check_limit("login", login_key, limiter=active_limiter)
        if not allowed:
            raise limits.too_many(wait)

        try:
            user = accounts.login(db, body.email, body.password)
        except accounts.AccountError:
            limits.record_hit("login", login_key, limiter=active_limiter)
            raise

        limits.reset_limit("login", login_key, limiter=active_limiter)
        access = security.make_access_token(user, now_fn=clock)
        refresh = security.make_refresh_token(db, user, now_fn=clock)
        security.set_auth_cookies(response, access, refresh)
        return {"user": accounts.safe_user_profile(user)}

    @application.post("/api/auth/refresh")
    def refresh_route(
        request: Request,
        response: Response,
        db: Session = Depends(get_db),
    ):
        raw_refresh = request.cookies.get(security.REFRESH_COOKIE, "")
        try:
            user, new_access, new_refresh = security.rotate_refresh_token(
                db, raw_refresh, now_fn=clock
            )
        except HTTPException as exc:
            req_id = getattr(request.state, "request_id", new_request_id())
            err_resp = JSONResponse(
                status_code=exc.status_code,
                content=_error_body(_error_code_for_status(exc.status_code), str(exc.detail), req_id),
                headers={"X-Request-ID": req_id, "Cache-Control": "no-store"},
            )
            security.clear_auth_cookies(err_resp)
            return err_resp

        security.set_auth_cookies(response, new_access, new_refresh)
        return {"user": accounts.safe_user_profile(user)}

    @application.post("/api/auth/logout")
    def logout_route(
        request: Request,
        response: Response,
        db: Session = Depends(get_db),
    ):
        raw_access = request.cookies.get(security.ACCESS_COOKIE, "")
        if raw_access:
            try:
                claims = security.read_token(raw_access, now_fn=clock)
                security.revoke_access_token(db, claims)
            except HTTPException:
                pass
        raw_refresh = request.cookies.get(security.REFRESH_COOKIE, "")
        security.revoke_refresh_token(db, raw_refresh, now_fn=clock)
        security.clear_auth_cookies(response)
        return {"ok": True}

    @application.post("/api/auth/logout-all")
    def logout_all_route(
        response: Response,
        user: User = Depends(get_player),
        db: Session = Depends(get_db),
    ):
        security.revoke_player(db, user.id, now_fn=clock)
        security.clear_auth_cookies(response)
        return {"ok": True}

    @application.post("/api/auth/forgot")
    def forgot_route(
        body: ForgotRequest,
        request: Request,
        db: Session = Depends(get_db),
        active_limiter: limits.RateLimiter = Depends(get_limiter),
    ):
        ip = limits.client_ip(request)
        limits.take("forgot_ip", ip, limiter=active_limiter)
        norm_email = (body.email or "").strip().lower()
        if norm_email:
            limits.take("forgot", f"{ip}:{norm_email}", limiter=active_limiter)

        enabled = config.reset_email_enabled()
        if enabled:
            accounts.request_reset(
                db,
                body.email,
                send_mail=request.app.state.send_mail,
                now_fn=_clock_dt,
            )
        return {
            "message": "If that email has an account, a link is on its way.",
            "reset_enabled": enabled,
        }

    @application.post("/api/auth/reset")
    def reset_route(
        body: ResetRequest,
        response: Response,
        db: Session = Depends(get_db),
    ):
        accounts.reset_password(
            db,
            body.code,
            body.new_password,
            again=body.password_again,
            now_fn=_clock_dt,
        )
        security.clear_auth_cookies(response)
        return {"message": "Password has been reset. Please sign in again."}

    @application.get("/api/me")
    def me_route(user: User = Depends(get_player)):
        return {"user": accounts.safe_user_profile(user)}

    @application.patch("/api/account/username")
    def change_username_route(
        body: ChangeUsernameRequest,
        user: User = Depends(get_player),
        db: Session = Depends(get_db),
    ):
        updated = accounts.change_username(db, user, body.current_password, body.username)
        return {"user": accounts.safe_user_profile(updated)}

    @application.patch("/api/account/password")
    def change_password_route(
        body: ChangePasswordRequest,
        response: Response,
        user: User = Depends(get_player),
        db: Session = Depends(get_db),
    ):
        accounts.change_password(
            db,
            user,
            body.current_password,
            body.new_password,
            body.password_again,
            now_fn=_clock_dt,
        )
        security.clear_auth_cookies(response)
        return {"ok": True}

    @application.post("/api/account/delete")
    def delete_account_route(
        body: DeleteAccountRequest,
        response: Response,
        user: User = Depends(get_player),
        db: Session = Depends(get_db),
    ):
        accounts.delete_account(db, user, body.current_password)
        results.invalidate_cache()
        security.clear_auth_cookies(response)
        return {"ok": True}

    @application.get("/api/leaderboard/{game}")
    def leaderboard_route(
        game: str,
        user: User = Depends(get_player),
        db: Session = Depends(get_db),
        active_limiter: limits.RateLimiter = Depends(get_limiter),
    ):
        limits.take("leaderboard", str(user.id), limiter=active_limiter)
        return results.board(db, game, user.id, clock=clock or time.time)

    def _require_internal(x_internal_secret: str) -> None:
        expected = config.internal_secret()
        if not x_internal_secret or not hmac.compare_digest(x_internal_secret, expected):
            raise HTTPException(status_code=403, detail="Only internal services may call this.")

    @application.post("/internal/budget/reserve")
    def reserve_budget_route(
        body: ReserveBudgetRequest,
        request: Request,
        x_internal_secret: str = Header(default=""),
        active_limiter: limits.RateLimiter = Depends(get_limiter),
    ):
        _require_internal(x_internal_secret)
        try:
            held = limits.reserve_model_tokens(
                body.player_id, body.tokens, limiter=active_limiter, now=_clock_ts()
            )
        except HTTPException as exc:
            if exc.status_code == 429 and os.environ.get("ARCADE_SILENCE_LOGS", "").strip() != "1":
                logs.log_event(
                    "model_budget_refused",
                    level="WARNING",
                    service="gateway",
                    request_id=request.headers.get("x-request-id", ""),
                    player_id=body.player_id,
                    game=body.game,
                    step=body.step,
                    tokens_requested=body.tokens,
                )
            raise
        return held

    @application.post("/internal/budget/settle")
    def settle_budget_route(
        body: SettleBudgetRequest,
        x_internal_secret: str = Header(default=""),
        active_limiter: limits.RateLimiter = Depends(get_limiter),
    ):
        _require_internal(x_internal_secret)
        return limits.settle_model_tokens(
            body.player_id, body.reservation_id, body.actual_tokens, limiter=active_limiter
        )

    @application.get("/api/account/budget")
    def account_budget_route(
        user: User = Depends(get_player),
        active_limiter: limits.RateLimiter = Depends(get_limiter),
    ):
        return limits.model_token_usage(user.id, limiter=active_limiter, now=_clock_ts())

    @application.get("/api/account/model-provider")
    def get_model_provider(user: User = Depends(get_player), db: Session = Depends(get_db)):
        return _model_preferences(db, user.id)

    @application.patch("/api/account/model-provider")
    def set_model_provider(
        body: ModelPreferenceRequest,
        user: User = Depends(get_player),
        db: Session = Depends(get_db),
    ):
        if player_settings.player_mode_enabled():
            raise HTTPException(status_code=403, detail="Change your model provider in Player Setup.")
        if body.provider != "default" and body.provider not in configured_provider_models():
            label = SELECTABLE_PROVIDERS[body.provider]
            raise HTTPException(status_code=400, detail=f"Add the {label} model name and API key to the server settings first.")
        insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else postgres_insert
        stmt = insert(ModelPreference).values(user_id=user.id, provider=body.provider)
        db.execute(stmt.on_conflict_do_update(index_elements=[ModelPreference.user_id], set_={"provider": body.provider}))
        db.commit()
        return _model_preferences(db, user.id)

    @application.api_route("/api/games/{game}/{path:path}", methods=["GET", "POST"])
    async def proxy_game_route(
        game: str,
        path: str,
        request: Request,
        user: User = Depends(get_player),
        db: Session = Depends(get_db),
        active_limiter: limits.RateLimiter = Depends(get_limiter),
    ):
        clean = path.strip("/")
        if request.method == "GET":
            rule = "poll"
        elif request.method == "POST" and clean in {"games", "orders"}:
            rule = "new_game"
        else:
            rule = "action"
        limits.take(rule, str(user.id), limiter=active_limiter)
        # The daily model-token budget is charged per model call by the game services
        # (shared/budget.py -> /internal/budget/reserve), not per click here.

        payload = None
        if request.method != "GET":
            raw = await request.body()
            if raw:
                try:
                    payload = json.loads(raw)
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail="Invalid JSON request body.") from exc

        req_id = getattr(request.state, "request_id", new_request_id())
        accept_hdr = request.headers.get("accept", "")
        provider = ""
        if request.method == "POST" and (models := configured_provider_models()):
            preference = db.get(ModelPreference, user.id)
            if preference and preference.provider in models:
                provider = preference.provider
        if (
            request.method == "POST"
            and game == "mystery"
            and clean.endswith("/ask")
            and "text/event-stream" in accept_hdr.lower()
        ):
            stream = proxy.stream_forward(
                game,
                clean,
                request.method,
                user,
                payload,
                request_id=req_id,
                provider=provider,
                accept=accept_hdr,
                transport=request.app.state.proxy_transport,
            )
            return StreamingResponse(stream, media_type="text/event-stream")

        upstream = await proxy.forward(
            game,
            clean,
            request.method,
            user,
            payload,
            request_id=req_id,
            provider=provider,
            accept=accept_hdr or None,
            transport=request.app.state.proxy_transport,
        )
        media_type = upstream.headers.get("content-type", "application/json")
        if upstream.status_code == 200 and "application/json" in media_type.lower():
            try:
                parsed = upstream.json()
                term = parsed.get("terminal_result") if isinstance(parsed, dict) else None
                if isinstance(term, dict) and term.get("game") == game and term.get("game_ref"):
                    recorded = results.record_result(
                        db,
                        user.id,
                        game,
                        str(term["game_ref"]),
                        str(term.get("outcome", "")),
                        int(term.get("points", 0)),
                        int(term.get("effort", 0)),
                    )
                    if recorded and os.environ.get("ARCADE_SILENCE_LOGS", "").strip() != "1":
                        logs.log_event(
                            "result_recorded",
                            level="INFO",
                            service="gateway",
                            request_id=req_id,
                            player_id=user.game_id,
                            game=game,
                            game_id=str(term["game_ref"]),
                            outcome=str(term.get("outcome", "")),
                        )
            except Exception:
                pass
        passthrough = {}
        if upstream.status_code in (429, 503) and upstream.headers.get("retry-after", "").isdigit():
            passthrough["Retry-After"] = upstream.headers["retry-after"]
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            media_type=media_type,
            headers=passthrough,
        )

    @application.get("/api/setup/status")
    def setup_status_route():
        return player_settings.public_status()

    @application.post("/api/setup/test-key")
    def setup_test_key_route(body: SetupTestKeyRequest):
        if not player_settings.player_mode_enabled():
            raise HTTPException(status_code=403, detail="Player setup is disabled in developer mode.")
        ok, message = player_settings.test_llm_key(
            body.provider,
            body.model,
            body.api_key,
            body.base_url,
        )
        return {"ok": ok, "message": message}

    @application.post("/api/setup/save")
    def setup_save_route(body: SetupSaveRequest):
        if not player_settings.player_mode_enabled():
            raise HTTPException(status_code=403, detail="Player setup is disabled in developer mode.")
        prov = body.provider.strip().lower()
        if prov != "fake":
            try:
                endpoint = model_base_url(prov, body.base_url)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
            if not body.model.strip():
                raise HTTPException(status_code=400, detail="Enter a model name.")
            if not body.api_key.strip():
                current = player_settings.load_settings()
                same_provider = current.get("LLM_PROVIDER") == prov
                if same_provider and current.get("LLM_API_KEY"):
                    try:
                        same_provider = model_base_url(prov, current.get("LLM_BASE_URL", "")) == endpoint
                    except ValueError:
                        same_provider = False
                if not same_provider or not current.get("LLM_API_KEY"):
                    raise HTTPException(status_code=400, detail="Enter an API key for the selected provider address.")
        settings = body.model_dump(exclude_unset=True)
        settings.update(model=body.model, base_url=body.base_url)
        player_settings.save_settings(settings)
        return {"ok": True, "status": player_settings.public_status()}

    static_dir_env = os.environ.get("PLAYER_STATIC_DIR", "").strip()
    if static_dir_env:
        static_root = Path(static_dir_env).resolve()
        if static_root.is_dir():

            @application.get("/{full_path:path}", include_in_schema=False)
            def serve_player_spa(full_path: str):
                clean = full_path.strip("/")
                if clean == "api" or clean.startswith("api/") or clean == "internal" or clean.startswith("internal/"):
                    raise HTTPException(status_code=404, detail="Endpoint not found.")

                candidates = []
                if not clean:
                    candidates.append(static_root / "index.html")
                else:
                    candidates.extend(
                        [
                            static_root / clean,
                            static_root / clean / "index.html",
                            static_root / f"{clean}.html",
                        ]
                    )
                for candidate in candidates:
                    resolved = candidate.resolve()
                    if resolved.is_relative_to(static_root) and resolved.is_file():
                        return FileResponse(resolved)

                for fallback_name in ("200.html", "index.html", "404.html"):
                    fallback = (static_root / fallback_name).resolve()
                    if fallback.is_relative_to(static_root) and fallback.is_file():
                        return FileResponse(fallback)
                raise HTTPException(status_code=404, detail="Page not found.")

    return application


app = create_app()
