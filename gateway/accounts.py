"""Account registration, authentication, profile updates, and password resets."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import timedelta
from typing import Callable

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from gateway import config, mailer
from gateway.db import RefreshToken, ResetToken, User, ensure_utc, now as utc_now

hasher = PasswordHasher()
DUMMY_HASH = hasher.hash(secrets.token_urlsafe(16))


class AccountError(Exception):
    """Domain validation or authentication failure surfaced cleanly by the gateway."""

    def __init__(self, message: str, status: int = 400, code: str = "account_error") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def digest(text: str) -> str:
    """Return the SHA-256 hex digest of a token or secret."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clean_email(email: str) -> str:
    """Trim, validate format, and normalize an email address to lowercase."""
    try:
        return validate_email((email or "").strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise AccountError("Type a real email address.", status=400, code="invalid_email") from exc


def check_username(username: str) -> str:
    """Validate username format and reject reserved/offensive names."""
    cleaned = (username or "").strip()
    if not re.fullmatch(config.USERNAME_PATTERN, cleaned):
        raise AccountError(
            "Username must be 3 to 20 characters using letters, numbers, and underscores only.",
            status=400,
            code="invalid_username",
        )
    if cleaned.lower() in config.RESERVED_NAMES:
        raise AccountError(
            "That username is reserved. Please choose another.",
            status=400,
            code="reserved_username",
        )
    return cleaned


def check_password(password: str, email: str, username: str) -> None:
    """Enforce password length, common-password, and identity-similarity rules."""
    if not isinstance(password, str) or len(password) < config.MIN_PASSWORD:
        raise AccountError(
            f"Password must be at least {config.MIN_PASSWORD} characters long.",
            status=400,
            code="weak_password",
        )
    if len(password) > config.MAX_PASSWORD:
        raise AccountError(
            f"Password must be at most {config.MAX_PASSWORD} characters long.",
            status=400,
            code="password_too_long",
        )
    lowered = password.lower()
    if lowered in config.COMMON_PASSWORDS:
        raise AccountError(
            "Password is too common. Choose a stronger passphrase.",
            status=400,
            code="common_password",
        )
    if lowered == (email or "").strip().lower():
        raise AccountError(
            "Password cannot be the same as your email address.",
            status=400,
            code="password_matches_email",
        )
    if lowered == (username or "").strip().lower():
        raise AccountError(
            "Password cannot be the same as your username.",
            status=400,
            code="password_matches_username",
        )


def _generate_game_id(db: Session) -> str:
    """Create a unique public Game ID (e.g., AA-1A2B3C4D) that never changes."""
    for _ in range(10):
        candidate = "AA-" + secrets.token_hex(4).upper()
        exists = db.scalar(select(User.id).where(User.game_id == candidate))
        if exists is None:
            return candidate
    raise RuntimeError("Could not allocate a unique public Game ID.")


def register(db: Session, email: str, username: str, password: str, again: str) -> User:
    """Validate registration inputs in order, hash password with Argon2, and persist user."""
    normalized_email = clean_email(email)
    cleaned_username = check_username(username)
    check_password(password, normalized_email, cleaned_username)
    if not isinstance(again, str) or not hmac.compare_digest(password, again):
        raise AccountError(
            "Passwords do not match.",
            status=400,
            code="password_mismatch",
        )

    user = User(
        email=normalized_email,
        username=cleaned_username,
        game_id=_generate_game_id(db),
        password_hash=hasher.hash(password),
        role="player",
        token_version=0,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AccountError(
            "That email or username is taken.",
            status=409,
            code="duplicate_account",
        ) from exc
    db.refresh(user)
    return user


def login(db: Session, email: str, password: str) -> User:
    """Authenticate by email and password with constant-work dummy verification."""
    normalized = (email or "").strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == normalized))
    if user is None:
        try:
            hasher.verify(DUMMY_HASH, password or "")
        except Exception:
            pass
        raise AccountError("Email or password is wrong.", status=401, code="invalid_credentials")

    try:
        hasher.verify(user.password_hash, password or "")
    except (VerifyMismatchError, InvalidHashError) as exc:
        raise AccountError("Email or password is wrong.", status=401, code="invalid_credentials") from exc

    if hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hasher.hash(password)
        db.commit()
        db.refresh(user)
    return user


def request_reset(
    db: Session,
    email: str,
    *,
    send_mail: Callable[[str, str], None] | None = None,
    now_fn: Callable[[], object] | None = None,
) -> None:
    """Create a single-use reset token digest and email it if the account exists."""
    normalized = (email or "").strip().lower()
    if not normalized:
        return

    user = db.scalar(select(User).where(func.lower(User.email) == normalized))
    if user is None:
        return

    current_dt = ensure_utc(now_fn() if now_fn else utc_now())
    raw_token = secrets.token_urlsafe(32)
    reset_row = ResetToken(
        token_hash=digest(raw_token),
        user_id=user.id,
        expires_at=current_dt + timedelta(minutes=config.RESET_MINUTES),
        used_at=None,
    )
    db.add(reset_row)
    db.commit()

    sender = send_mail or mailer.send_reset_email
    sender(user.email, raw_token)


def reset_password(
    db: Session,
    token: str,
    new_password: str,
    *,
    again: str | None = None,
    now_fn: Callable[[], object] | None = None,
) -> User:
    """Consume a valid reset token, update password hash, and revoke all existing sessions."""
    raw_token = (token or "").strip()
    if not raw_token:
        raise AccountError("Reset code is invalid or expired.", status=400, code="invalid_reset_token")

    current_dt = ensure_utc(now_fn() if now_fn else utc_now())
    reset_row = db.scalar(select(ResetToken).where(ResetToken.token_hash == digest(raw_token)))
    if (
        reset_row is None
        or reset_row.used_at is not None
        or ensure_utc(reset_row.expires_at) <= current_dt
    ):
        raise AccountError("Reset code is invalid or expired.", status=400, code="invalid_reset_token")

    user = db.get(User, reset_row.user_id)
    if user is None:
        raise AccountError("Reset code is invalid or expired.", status=400, code="invalid_reset_token")

    check_password(new_password, user.email, user.username)
    if again is not None and not hmac.compare_digest(new_password, again):
        raise AccountError("Passwords do not match.", status=400, code="password_mismatch")

    user.password_hash = hasher.hash(new_password)
    user.token_version += 1
    reset_row.used_at = current_dt
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=current_dt)
    )
    db.commit()
    db.refresh(user)
    return user


def _verify_current_password(user: User, current_password: str) -> None:
    try:
        hasher.verify(user.password_hash, current_password or "")
    except (VerifyMismatchError, InvalidHashError) as exc:
        raise AccountError(
            "Current password is incorrect.",
            status=401,
            code="invalid_current_password",
        ) from exc


def change_username(db: Session, user: User, current_password: str, new_username: str) -> User:
    """Verify current password and update username, enforcing uniqueness."""
    _verify_current_password(user, current_password)
    cleaned_username = check_username(new_username)
    user.username = cleaned_username
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AccountError("That username is taken.", status=409, code="duplicate_username") from exc
    db.refresh(user)
    return user


def change_password(
    db: Session,
    user: User,
    current_password: str,
    new_password: str,
    again: str,
    *,
    now_fn: Callable[[], object] | None = None,
) -> User:
    """Verify current password, update password hash, and revoke existing sessions."""
    _verify_current_password(user, current_password)
    check_password(new_password, user.email, user.username)
    if not isinstance(again, str) or not hmac.compare_digest(new_password, again):
        raise AccountError("Passwords do not match.", status=400, code="password_mismatch")

    current_dt = ensure_utc(now_fn() if now_fn else utc_now())
    user.password_hash = hasher.hash(new_password)
    user.token_version += 1
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=current_dt)
    )
    db.commit()
    db.refresh(user)
    return user


def delete_account(db: Session, user: User, current_password: str) -> None:
    """Verify current password and delete the player account and cascaded data."""
    _verify_current_password(user, current_password)
    db.delete(user)
    db.commit()


def safe_user_profile(user: User) -> dict[str, str]:
    """Return browser-safe profile fields without any password hashes or secrets."""
    return {
        "username": user.username,
        "game_id": user.game_id,
        "role": user.role,
        "email": user.email,
        "created_at": ensure_utc(user.created_at).isoformat(),
    }
