"""JWT access tokens, rotating refresh tokens, revocation, and cookie helpers."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable

import jwt
from fastapi import HTTPException, Request, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from gateway import accounts, config
from gateway.db import RefreshToken, RevokedToken, User, ensure_utc, now as utc_now

ACCESS_COOKIE = "arcade_access"
REFRESH_COOKIE = "arcade_refresh"


def _now_ts(now_fn: Callable[[], float] | None) -> float:
    return time.time() if now_fn is None else float(now_fn())


def _now_dt(now_fn: Callable[[], float] | None) -> datetime:
    if now_fn is None:
        return utc_now()
    return datetime.fromtimestamp(float(now_fn()), tz=timezone.utc)


def make_access_token(user: User, *, now_fn: Callable[[], float] | None = None) -> str:
    """Create a signed short-lived access JWT with no private user fields."""
    iat = int(_now_ts(now_fn))
    exp = iat + config.ACCESS_MINUTES * 60
    claims = {
        "sub": str(user.id),
        "iat": iat,
        "exp": exp,
        "jti": uuid.uuid4().hex,
        "role": user.role,
        "ver": int(user.token_version),
    }
    return jwt.encode(claims, config.jwt_secret(), algorithm=config.JWT_ALGORITHM)


def read_token(token: str, *, now_fn: Callable[[], float] | None = None) -> dict:
    """Decode and validate an access JWT using only the configured algorithm."""
    if not token or not isinstance(token, str):
        raise HTTPException(status_code=401, detail="Authentication required.")

    options = {
        "require": ["exp", "sub", "jti", "iat", "role", "ver"],
        "verify_exp": now_fn is None,
    }
    try:
        claims = jwt.decode(
            token,
            config.jwt_secret(),
            algorithms=[config.JWT_ALGORITHM],
            options=options,
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired session.") from exc

    if now_fn is not None and int(claims["exp"]) <= int(now_fn()):
        raise HTTPException(status_code=401, detail="Invalid or expired session.")

    try:
        int(claims["sub"])
        int(claims["ver"])
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired session.") from exc

    return claims


def make_refresh_token(
    db: Session,
    user: User,
    family: str | None = None,
    *,
    now_fn: Callable[[], float] | None = None,
) -> str:
    """Create and persist a hashed refresh token within a rotation family."""
    import secrets

    raw_token = secrets.token_urlsafe(32)
    current_dt = _now_dt(now_fn)
    row = RefreshToken(
        token_hash=accounts.digest(raw_token),
        family_id=family or uuid.uuid4().hex,
        user_id=user.id,
        expires_at=current_dt + timedelta(days=config.REFRESH_DAYS),
        used_at=None,
        revoked_at=None,
    )
    db.add(row)
    db.commit()
    return raw_token


def rotate_refresh_token(
    db: Session,
    token: str,
    *,
    now_fn: Callable[[], float] | None = None,
) -> tuple[User, str, str]:
    """Rotate a refresh token, revoking the whole family if reuse is detected."""
    import secrets

    if not token:
        raise HTTPException(status_code=401, detail="Refresh token missing.")

    current_dt = _now_dt(now_fn)
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == accounts.digest(token)))
    if row is None:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token.")

    if row.used_at is not None:
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=current_dt)
        )
        user = db.get(User, row.user_id)
        if user is not None:
            user.token_version += 1
        db.commit()
        raise HTTPException(status_code=401, detail="Session revoked due to token reuse.")

    if row.revoked_at is not None or ensure_utc(row.expires_at) <= current_dt:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token.")

    user = db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token.")

    row.used_at = current_dt
    new_refresh = secrets.token_urlsafe(32)
    db.add(
        RefreshToken(
            token_hash=accounts.digest(new_refresh),
            family_id=row.family_id,
            user_id=user.id,
            expires_at=row.expires_at,
            used_at=None,
            revoked_at=None,
        )
    )
    db.commit()
    db.refresh(user)
    new_access = make_access_token(user, now_fn=now_fn)
    return user, new_access, new_refresh


def revoke_player(
    db: Session,
    user_id: int,
    *,
    now_fn: Callable[[], float] | None = None,
) -> None:
    """Revoke all active access and refresh tokens for a player."""
    current_dt = _now_dt(now_fn)
    user = db.get(User, user_id)
    if user is not None:
        user.token_version += 1
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=current_dt)
    )
    db.commit()


def revoke_access_token(db: Session, claims: dict) -> None:
    """Record a single access JWT's jti as revoked until its expiry."""
    jti = claims.get("jti")
    sub = claims.get("sub")
    exp = claims.get("exp")
    if not jti or not sub or not exp:
        return
    if db.get(RevokedToken, jti) is None:
        user_id = int(sub)
        if db.get(User, user_id) is not None:
            db.add(
                RevokedToken(
                    jti=str(jti),
                    user_id=user_id,
                    expires_at=datetime.fromtimestamp(int(exp), tz=timezone.utc),
                )
            )
            db.commit()


def revoke_refresh_token(
    db: Session,
    raw_token: str | None,
    *,
    now_fn: Callable[[], float] | None = None,
) -> None:
    """Revoke a specific refresh token if present."""
    if not raw_token:
        return
    current_dt = _now_dt(now_fn)
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == accounts.digest(raw_token)))
    if row is not None and row.revoked_at is None:
        row.revoked_at = current_dt
        db.commit()


def current_player(
    request: Request,
    db: Session,
    *,
    now_fn: Callable[[], float] | None = None,
) -> User:
    """Verify the HttpOnly access cookie, revocation state, and player existence."""
    token = request.cookies.get(ACCESS_COOKIE, "")
    claims = read_token(token, now_fn=now_fn)
    if db.get(RevokedToken, claims["jti"]) is not None:
        raise HTTPException(status_code=401, detail="Session has been signed out.")

    user = db.get(User, int(claims["sub"]))
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired session.")
    if int(claims["ver"]) != int(user.token_version):
        raise HTTPException(status_code=401, detail="Session has been revoked.")
    return user


def set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    """Attach HttpOnly browser-session cookies (Secure when configured)."""
    secure = config.cookie_secure()
    response.set_cookie(
        key=ACCESS_COOKIE,
        value=access_token,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=refresh_token,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )


def clear_auth_cookies(response: Response) -> None:
    """Clear auth cookies on sign-out or account deletion."""
    secure = config.cookie_secure()
    response.delete_cookie(
        key=ACCESS_COOKIE,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
    response.delete_cookie(
        key=REFRESH_COOKIE,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
