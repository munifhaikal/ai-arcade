"""Account validation, Argon2 hashing, reset flow, and cascade deletion tests."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from gateway import accounts, config
from gateway.db import RefreshToken, ResetToken, Result, RevokedToken, User


def _register(client, email="PlayerOne@Example.COM", username="Player_One", password="correct-horse-battery"):
    return client.post(
        "/api/auth/register",
        json={
            "email": email,
            "username": username,
            "password": password,
            "password_again": password,
        },
    )


def test_register_stores_argon2_hash_and_never_returns_secrets(db_engine, make_client) -> None:
    client = make_client()
    raw_pw = "MyStrongPassphrase!99"
    resp = _register(client, email="  Alice@Example.COM ", username="Alice_99", password=raw_pw)
    assert resp.status_code == 201
    body = resp.json()
    assert body["user"]["email"] == "alice@example.com"
    assert body["user"]["username"] == "Alice_99"
    assert body["user"]["game_id"].startswith("AA-")
    assert "password" not in str(body).lower()
    assert "argon2" not in str(body).lower()

    with Session(db_engine) as db:
        user = db.scalar(select(User).where(User.email == "alice@example.com"))
        assert user is not None
        assert user.password_hash.startswith("$argon2")
        assert raw_pw not in user.password_hash


def test_register_rejects_weak_common_mismatched_and_reserved_inputs(make_client) -> None:
    client = make_client()

    # Too short (<10)
    r_short = _register(client, password="short1234")
    assert r_short.status_code == 400

    # Common password
    r_common = _register(client, password="password123")
    assert r_common.status_code == 400

    # Matches email
    r_email_pw = _register(client, email="same@example.com", password="same@example.com")
    assert r_email_pw.status_code == 400

    # Matches username
    r_user_pw = _register(client, username="SameName_1", password="samename_1")
    assert r_user_pw.status_code == 400

    # Too long (>256)
    r_long = _register(client, password="x" * (config.MAX_PASSWORD + 1))
    assert r_long.status_code == 400

    # Password mismatch
    r_mismatch = client.post(
        "/api/auth/register",
        json={
            "email": "bob@example.com",
            "username": "Bob_Player",
            "password": "ValidPassword123!",
            "password_again": "DifferentPassword123!",
        },
    )
    assert r_mismatch.status_code == 400

    # Reserved username
    r_reserved = _register(client, email="bob@example.com", username="Admin", password="ValidPassword123!")
    assert r_reserved.status_code == 400

    # Bad username characters
    r_bad_user = _register(client, email="bob@example.com", username="bad-user!", password="ValidPassword123!")
    assert r_bad_user.status_code == 400

    # Bad email
    r_bad_email = _register(client, email="not-an-email", username="Bob_Player", password="ValidPassword123!")
    assert r_bad_email.status_code == 400


def test_case_insensitive_duplicate_email_and_username_refused(make_client) -> None:
    client = make_client()
    assert _register(client, email="Alice@Example.com", username="Alice_One").status_code == 201

    dup_email = _register(client, email="alice@example.com", username="Other_User")
    assert dup_email.status_code == 409

    dup_user = _register(client, email="other@example.com", username="ALICE_ONE")
    assert dup_user.status_code == 409


def test_login_unknown_email_and_wrong_password_return_identical_error(make_client) -> None:
    client = make_client()
    assert _register(client, email="real@example.com", username="RealPlayer").status_code == 201

    wrong_pw = client.post(
        "/api/auth/login",
        json={"email": "real@example.com", "password": "wrong-password-123"},
    )
    unknown_email = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "wrong-password-123"},
    )

    assert wrong_pw.status_code == 401
    assert unknown_email.status_code == 401
    assert wrong_pw.json()["error"] == unknown_email.json()["error"]


def test_forgot_and_reset_password_single_use_expiry_and_session_revocation(
    db_engine, make_client, fake_clock, sent_mails
) -> None:
    client = make_client()
    assert _register(client, email="reset@example.com", username="ResetUser").status_code == 201

    # Capture an active session cookie before reset
    assert client.get("/api/me").status_code == 200
    old_cookies = dict(client.cookies)

    # Generic response for known and unknown emails
    r_unknown = client.post("/api/auth/forgot", json={"email": "unknown@example.com"})
    r_known = client.post("/api/auth/forgot", json={"email": "reset@example.com"})
    assert r_unknown.status_code == 200
    assert r_known.status_code == 200
    assert r_unknown.json()["message"] == r_known.json()["message"]
    assert len(sent_mails) == 1
    sent_to, reset_code = sent_mails[0]
    assert sent_to == "reset@example.com"

    # Stored reset token is hashed, not raw
    with Session(db_engine) as db:
        row = db.scalar(select(ResetToken))
        assert row is not None
        assert row.token_hash == accounts.digest(reset_code)
        assert row.token_hash != reset_code

    # Complete reset
    new_pw = "BrandNewPassphrase!2026"
    r_reset = client.post(
        "/api/auth/reset",
        json={"code": reset_code, "new_password": new_pw, "password_again": new_pw},
    )
    assert r_reset.status_code == 200

    # Reuse of same code fails
    r_reuse = client.post(
        "/api/auth/reset",
        json={"code": reset_code, "new_password": "AnotherNewPassword!2", "password_again": "AnotherNewPassword!2"},
    )
    assert r_reuse.status_code == 400

    # Old session is now invalid
    client2 = make_client()
    client2.cookies.update(old_cookies)
    assert client2.get("/api/me").status_code == 401

    # Expired reset token fails
    sent_mails.clear()
    assert client.post("/api/auth/forgot", json={"email": "reset@example.com"}).status_code == 200
    expired_code = sent_mails[0][1]
    fake_clock.advance((config.RESET_MINUTES * 60) + 5)
    r_expired = client.post(
        "/api/auth/reset",
        json={"code": expired_code, "new_password": "AnotherValidPass!99", "password_again": "AnotherValidPass!99"},
    )
    assert r_expired.status_code == 400

    # New password works for login
    r_login = client.post("/api/auth/login", json={"email": "reset@example.com", "password": new_pw})
    assert r_login.status_code == 200


def test_account_updates_and_delete_cascade_on_sqlite_and_postgres(
    db_engine, make_client, sent_mails
) -> None:
    client = make_client()
    pw = "InitialPassphrase!1"
    assert _register(client, email="cascade@example.com", username="CascadeUser", password=pw).status_code == 201

    # Wrong current password rejected for username, password change, and delete
    assert client.patch(
        "/api/account/username",
        json={"current_password": "wrong-password", "username": "NewName_1"},
    ).status_code == 401
    assert client.patch(
        "/api/account/password",
        json={
            "current_password": "wrong-password",
            "new_password": "UpdatedPassphrase!2",
            "password_again": "UpdatedPassphrase!2",
        },
    ).status_code == 401
    assert client.post("/api/account/delete", json={"current_password": "wrong-password"}).status_code == 401

    # Valid username change
    r_user = client.patch(
        "/api/account/username",
        json={"current_password": pw, "username": "Cascade_Renamed"},
    )
    assert r_user.status_code == 200
    assert r_user.json()["user"]["username"] == "Cascade_Renamed"

    # Seed related rows (ResetToken, RevokedToken, Result) to verify cascade delete
    assert client.post("/api/auth/forgot", json={"email": "cascade@example.com"}).status_code == 200
    with Session(db_engine) as db:
        user = db.scalar(select(User).where(User.email == "cascade@example.com"))
        assert user is not None
        db.add(RevokedToken(jti="jti-cascade-test", user_id=user.id, expires_at=user.created_at))
        db.add(
            Result(
                user_id=user.id,
                game="mystery",
                game_ref="mystery-cascade-1",
                outcome="won",
                points=1,
                effort=4,
            )
        )
        db.commit()

    # Delete account
    r_del = client.post("/api/account/delete", json={"current_password": pw})
    assert r_del.status_code == 200
    assert client.get("/api/me").status_code == 401

    # Verify all cascaded rows are removed
    with Session(db_engine) as db:
        assert db.scalar(select(User).where(User.email == "cascade@example.com")) is None
        assert db.scalars(select(ResetToken)).all() == []
        assert db.scalars(select(RefreshToken)).all() == []
        assert db.scalars(select(RevokedToken)).all() == []
        assert db.scalars(select(Result)).all() == []
