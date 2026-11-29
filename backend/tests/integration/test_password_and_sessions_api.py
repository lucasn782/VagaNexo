from __future__ import annotations

import base64
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Lock

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.email_provider import FakeEmailProvider
from app.auth.exceptions import (
    AuthenticationRequiredError,
    InvalidCredentialsError,
    RateLimitExceededError,
)
from app.auth.outbox import EmailOutboxService
from app.auth.outbox_crypto import OutboxCrypto
from app.auth.rate_limit import InMemoryRateLimiter
from app.auth.security import hash_token, verify_password
from app.auth.service import AuthService
from app.core.config import Settings, get_settings
from app.models.account_action_token import AccountActionToken
from app.models.auth_session import AuthSession
from app.models.email_outbox import EmailOutbox
from app.models.enums import ActionTokenPurpose, EmailOutboxStatus
from app.models.user import User


def _enable_security_email(monkeypatch) -> Settings:
    key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    settings = get_settings().model_copy(
        update={"email_outbox_encryption_keys": SecretStr(f"1:{key}")}
    )
    monkeypatch.setattr("app.auth.service.get_settings", lambda: settings)
    monkeypatch.setattr("app.auth.service.dispatch_outbox_email", lambda _outbox_id: None)
    return settings


def test_forgot_password_is_generic_and_reset_revokes_all_sessions(
    unauthenticated_client,
    db_session: Session,
    monkeypatch,
) -> None:
    settings = _enable_security_email(monkeypatch)
    service = AuthService(db_session, settings=settings, rate_limiter=InMemoryRateLimiter())
    user = service.create_user(email="reset-owner@example.com", password="OldPassword123!")

    first_login = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": "OldPassword123!"},
    )
    assert first_login.status_code == 200
    old_session_token = unauthenticated_client.cookies.get(settings.auth_session_cookie_name)
    assert old_session_token

    _, second_session_raw, _ = service.authenticate(
        email=user.email,
        password="OldPassword123!",
        client_ip="127.0.0.1",
        user_agent_summary="Second device",
    )
    second_session = db_session.scalar(
        select(AuthSession).where(AuthSession.token_hash == hash_token(second_session_raw))
    )
    assert second_session is not None

    # Migration marks previously verified accounts for a one-time reset and
    # invalidates their sessions before login is allowed again.
    user.password_reset_required = True
    db_session.commit()
    with pytest.raises(AuthenticationRequiredError):
        service.get_active_session(old_session_token)

    valid = unauthenticated_client.post(
        "/api/v1/auth/forgot-password",
        json={"email": user.email},
    )
    unknown = unauthenticated_client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "missing-reset@example.com"},
    )
    assert valid.status_code == unknown.status_code == 202
    assert valid.json() == unknown.json()

    outbox = db_session.scalar(
        select(EmailOutbox).where(
            EmailOutbox.user_id == user.id,
            EmailOutbox.template_name == "password_reset",
        )
    )
    assert outbox is not None and outbox.encrypted_payload
    payload = OutboxCrypto.from_settings(settings).decrypt_payload(
        outbox.encrypted_payload,
        key_version=outbox.payload_key_version,
        outbox_id=str(outbox.id),
        template_name=outbox.template_name,
    )
    token = payload["token"]
    token_row = db_session.scalar(
        select(AccountActionToken).where(
            AccountActionToken.user_id == user.id,
            AccountActionToken.purpose == ActionTokenPurpose.PASSWORD_RESET.value,
        )
    )
    assert token_row is not None
    assert token_row.token_hash == hash_token(token)
    assert token not in token_row.token_hash
    provider = FakeEmailProvider()
    assert EmailOutboxService.process_message(
        db_session,
        outbox_id=outbox.id,
        provider=provider,
        settings=settings,
    )
    assert len(provider.sent_messages) == 1
    assert "/reset-password#token=" in provider.sent_messages[0].text_body
    assert "?token=" not in provider.sent_messages[0].text_body

    reset = unauthenticated_client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "NewPassword456!"},
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["detail"] == "password reset; sign in with your new password"
    db_session.refresh(token_row)
    db_session.refresh(user)
    assert token_row.consumed_at is not None
    assert user.password_changed_at is not None
    assert user.password_reset_required is False
    changed_notice = db_session.scalar(
        select(EmailOutbox).where(
            EmailOutbox.user_id == user.id,
            EmailOutbox.template_name == "password_changed",
        )
    )
    assert changed_notice is not None
    assert EmailOutboxService.process_message(
        db_session,
        outbox_id=changed_notice.id,
        provider=provider,
        settings=settings,
    )
    assert "password was changed" in provider.sent_messages[-1].text_body

    for raw_token in (old_session_token,):
        with pytest.raises(AuthenticationRequiredError):
            service.get_active_session(raw_token)
    db_session.refresh(second_session)
    assert second_session.revoked_at is not None

    assert (
        unauthenticated_client.post(
            "/api/v1/auth/login",
            json={"email": user.email, "password": "NewPassword456!"},
        ).status_code
        == 200
    )
    assert (
        unauthenticated_client.post(
            "/api/v1/auth/login",
            json={"email": user.email, "password": "OldPassword123!"},
        ).status_code
        == 401
    )
    reused = unauthenticated_client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "AnotherPassword789!"},
    )
    assert reused.status_code == 400


def test_password_reset_request_rate_limit_applies_even_for_unknown_accounts(
    unauthenticated_client,
    monkeypatch,
) -> None:
    settings = _enable_security_email(monkeypatch).model_copy(
        update={"auth_password_reset_rate_limit_max_attempts": 2}
    )
    monkeypatch.setattr("app.auth.service.get_settings", lambda: settings)
    body = {"email": "unknown-account@example.com"}
    assert unauthenticated_client.post("/api/v1/auth/forgot-password", json=body).status_code == 202
    assert unauthenticated_client.post("/api/v1/auth/forgot-password", json=body).status_code == 202
    assert unauthenticated_client.post("/api/v1/auth/forgot-password", json=body).status_code == 429


def test_change_password_rotates_current_session_and_revokes_others(
    client,
    db_session: Session,
    monkeypatch,
) -> None:
    settings = _enable_security_email(monkeypatch)
    user = db_session.scalar(select(User).where(User.email == "default-test@example.com"))
    assert user is not None
    current_raw = client.cookies.get(settings.auth_session_cookie_name)
    assert current_raw
    current_session = db_session.scalar(
        select(AuthSession).where(AuthSession.token_hash == hash_token(current_raw))
    )
    assert current_session is not None

    service = AuthService(db_session, settings=settings, rate_limiter=InMemoryRateLimiter())
    _, other_raw, _ = service.authenticate(
        email=user.email,
        password="TestPassword123!",
        client_ip="127.0.0.2",
        user_agent_summary="Second browser",
    )
    old_hash = current_session.token_hash

    changed = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "TestPassword123!", "new_password": "UpdatedPassword456!"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["csrf_token"]
    with pytest.raises(AuthenticationRequiredError):
        service.get_active_session(current_raw)
    db_session.refresh(current_session)
    other = db_session.scalar(
        select(AuthSession).where(AuthSession.token_hash == hash_token(other_raw))
    )
    assert other is not None
    db_session.refresh(other)
    assert current_session.token_hash != old_hash
    assert current_session.revoked_at is None
    assert other.revoked_at is not None
    assert client.get("/api/v1/auth/me").status_code == 200
    with pytest.raises(AuthenticationRequiredError):
        service.get_active_session(other_raw)

    sessions = client.get("/api/v1/auth/sessions")
    assert sessions.status_code == 200
    assert len(sessions.json()) == 1
    record = sessions.json()[0]
    assert record["is_current"] is True
    assert record["user_agent_summary"]
    assert "token_hash" not in record

    csrf_missing = client.post(
        "/api/v1/auth/sessions/revoke-others",
        headers={"X-CSRF-Token": "invalid"},
    )
    assert csrf_missing.status_code == 403
    client.headers.update({"X-CSRF-Token": changed.json()["csrf_token"]})
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": user.email, "password": "UpdatedPassword456!"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": user.email, "password": "TestPassword123!"},
        ).status_code
        == 401
    )


def test_concurrent_login_failures_cannot_bypass_account_rate_limit(
    db_session: Session,
    test_engine: Engine,
    monkeypatch,
) -> None:
    workers = 5
    first_checks = Barrier(workers)
    completed_checks = Barrier(workers)

    class SynchronizedRateLimiter(InMemoryRateLimiter):
        def __init__(self) -> None:
            super().__init__(max_attempts=1, window_seconds=300, ip_max_attempts=1)
            self._calls = 0
            self._calls_lock = Lock()
            self.failures_recorded = 0

        def check_login_allowed(self, *, client_ip: str, normalized_email: str) -> None:
            with self._calls_lock:
                self._calls += 1
                synchronize = self._calls <= workers
            if synchronize:
                first_checks.wait(timeout=5)
                super().check_login_allowed(
                    client_ip=client_ip,
                    normalized_email=normalized_email,
                )
                completed_checks.wait(timeout=5)
                return
            super().check_login_allowed(client_ip=client_ip, normalized_email=normalized_email)

        def record_login_failure(self, *, client_ip: str, normalized_email: str) -> None:
            with self._calls_lock:
                self.failures_recorded += 1
            super().record_login_failure(
                client_ip=client_ip,
                normalized_email=normalized_email,
            )

    limiter = SynchronizedRateLimiter()
    verify_calls = 0
    verify_lock = Lock()

    def counted_verify_password(password_hash: str, password: str) -> bool:
        nonlocal verify_calls
        with verify_lock:
            verify_calls += 1
        return verify_password(password_hash, password)

    monkeypatch.setattr("app.auth.service.verify_password", counted_verify_password)
    settings = get_settings()
    service = AuthService(db_session, settings=settings, rate_limiter=limiter)
    user = service.create_user(email="login-rate-race@example.com", password="CorrectPassword123!")
    factory = sessionmaker(bind=test_engine, class_=Session, expire_on_commit=False)

    def failed_login(index: int) -> str:
        with factory() as session:
            contender = AuthService(session, settings=settings, rate_limiter=limiter)
            try:
                contender.authenticate(
                    email=user.email,
                    password=f"WrongPassword{index:03d}!",
                    client_ip=f"192.0.2.{index + 1}",
                )
            except RateLimitExceededError:
                session.rollback()
                return "rate_limited"
            except InvalidCredentialsError:
                session.rollback()
                return "invalid_credentials"
            return "unexpected_success"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(failed_login, range(workers)))

    assert outcomes.count("invalid_credentials") == 4
    assert outcomes.count("rate_limited") == 1
    assert "unexpected_success" not in outcomes
    # max_attempts=1 is the per-IP/per-account bucket. The limiter's deliberate
    # account-wide ceiling is max(4 * max_attempts, ip_max_attempts), hence four
    # admitted failures across four distinct IPs and the fifth denied before Argon2.
    assert limiter.acct_global_max_attempts == 4
    assert limiter.failures_recorded == 4
    assert verify_calls == 4


def test_concurrent_password_changes_serialize_on_the_user_row(
    db_session: Session,
    test_engine: Engine,
    monkeypatch,
) -> None:
    settings = _enable_security_email(monkeypatch)
    service = AuthService(db_session, settings=settings, rate_limiter=InMemoryRateLimiter())
    user = service.create_user(email="password-race@example.com", password="CurrentPassword123!")
    _, first_raw, _ = service.authenticate(
        email=user.email,
        password="CurrentPassword123!",
        client_ip="127.0.0.1",
        user_agent_summary="first browser",
    )
    _, second_raw, _ = service.authenticate(
        email=user.email,
        password="CurrentPassword123!",
        client_ip="127.0.0.2",
        user_agent_summary="second browser",
    )
    factory = sessionmaker(bind=test_engine, class_=Session, expire_on_commit=False)
    ready = Barrier(2)
    candidates = (
        (first_raw, "FirstNewPassword456!"),
        (second_raw, "SecondNewPassword789!"),
    )

    def change(candidate: tuple[str, str]) -> tuple[str, str | None]:
        raw_token, new_password = candidate
        with factory() as session:
            current = session.scalar(
                select(AuthSession).where(AuthSession.token_hash == hash_token(raw_token))
            )
            assert current is not None
            ready.wait(timeout=5)
            contender = AuthService(
                session,
                settings=settings,
                rate_limiter=InMemoryRateLimiter(),
            )
            try:
                rotated, _ = contender.change_password(
                    user_id=user.id,
                    current_session=current,
                    current_password="CurrentPassword123!",
                    new_password=new_password,
                    ip_prefix=None,
                    user_agent_summary="concurrent change",
                )
                return "success", rotated
            except (InvalidCredentialsError, AuthenticationRequiredError):
                session.rollback()
                return "rejected", None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(change, candidates))

    assert [kind for kind, _ in outcomes].count("success") == 1
    assert [kind for kind, _ in outcomes].count("rejected") == 1
    winner_index = next(index for index, (kind, _) in enumerate(outcomes) if kind == "success")
    winning_password = candidates[winner_index][1]
    db_session.expire_all()
    persisted_user = db_session.get(User, user.id)
    assert persisted_user is not None and persisted_user.password_hash is not None
    from app.auth.security import verify_password

    assert verify_password(persisted_user.password_hash, winning_password)
    assert not verify_password(persisted_user.password_hash, "CurrentPassword123!")
    assert not verify_password(persisted_user.password_hash, candidates[1 - winner_index][1])
    active = db_session.scalars(
        select(AuthSession).where(
            AuthSession.user_id == user.id,
            AuthSession.revoked_at.is_(None),
        )
    ).all()
    assert len(active) == 1
    assert outcomes[winner_index][1] is not None


def test_session_management_is_user_scoped_and_supports_revoke_others(
    client,
    db_session: Session,
    monkeypatch,
) -> None:
    settings = _enable_security_email(monkeypatch)
    owner = db_session.scalar(select(User).where(User.email == "default-test@example.com"))
    assert owner is not None
    service = AuthService(db_session, settings=settings, rate_limiter=InMemoryRateLimiter())
    _, own_raw, _ = service.authenticate(
        email=owner.email,
        password="TestPassword123!",
        client_ip="127.0.0.2",
    )
    stranger = service.create_user(
        email="session-stranger@example.com", password="OtherPassword123!"
    )
    _, stranger_raw, _ = service.authenticate(
        email=stranger.email,
        password="OtherPassword123!",
        client_ip="127.0.0.3",
    )

    stranger_session = db_session.scalar(
        select(AuthSession).where(AuthSession.token_hash == hash_token(stranger_raw))
    )
    own_other = db_session.scalar(
        select(AuthSession).where(AuthSession.token_hash == hash_token(own_raw))
    )
    assert stranger_session is not None and own_other is not None
    foreign_revoke = client.delete(f"/api/v1/auth/sessions/{stranger_session.id}")
    assert foreign_revoke.status_code == 404
    db_session.refresh(stranger_session)
    assert stranger_session.revoked_at is None

    revoked = client.post("/api/v1/auth/sessions/revoke-others")
    assert revoked.status_code == 200
    assert revoked.json() == {"revoked_count": 1}
    db_session.refresh(own_other)
    assert own_other.revoked_at is not None
    with pytest.raises(AuthenticationRequiredError):
        service.get_active_session(own_raw)
    service.get_active_session(stranger_raw)


def test_last_seen_updates_are_throttled(db_session: Session) -> None:
    service = AuthService(db_session, rate_limiter=InMemoryRateLimiter())
    user = service.create_user(email="last-seen@example.com", password="SeenPassword123!")
    _, raw_session, _ = service.authenticate(
        email=user.email,
        password="SeenPassword123!",
        client_ip="127.0.0.1",
    )
    auth_session = db_session.scalar(
        select(AuthSession).where(AuthSession.token_hash == hash_token(raw_session))
    )
    assert auth_session is not None

    original = datetime.now(UTC) - timedelta(seconds=10)
    auth_session.last_seen_at = original
    db_session.commit()
    service.get_active_session(raw_session)
    db_session.refresh(auth_session)
    assert auth_session.last_seen_at == original

    stale = datetime.now(UTC) - timedelta(minutes=2)
    auth_session.last_seen_at = stale
    db_session.commit()
    service.get_active_session(raw_session)
    db_session.refresh(auth_session)
    assert auth_session.last_seen_at > stale


def test_expired_session_metadata_and_retention_cleanup(db_session: Session) -> None:
    from app.auth.maintenance import purge_expired_auth_data

    settings = get_settings().model_copy(
        update={
            "auth_session_retention_days": 30,
            "auth_action_token_retention_days": 30,
            "auth_email_outbox_retention_days": 30,
            "auth_cleanup_batch_size": 2,
        }
    )
    now = datetime.now(UTC)
    owner = AuthService(db_session).create_user(
        email="cleanup-owner@example.com", password="CleanPassword123!"
    )
    db_session.add_all(
        [
            AuthSession(
                user_id=owner.id,
                token_hash=f"expired-session-{index}".ljust(64, "x"),
                csrf_token_hash=f"csrf-session-{index}".ljust(64, "x"),
                created_at=now - timedelta(days=90),
                last_seen_at=now - timedelta(days=90),
                expires_at=now - timedelta(days=31),
            )
            for index in range(3)
        ]
    )
    expired_token = AccountActionToken(
        user_id=owner.id,
        purpose=ActionTokenPurpose.PASSWORD_RESET.value,
        token_hash="a" * 64,
        created_at=now - timedelta(days=90),
        expires_at=now - timedelta(days=31),
    )
    expired_outbox = EmailOutbox(
        user_id=owner.id,
        recipient_email=owner.email,
        template_name="password_changed",
        status=EmailOutboxStatus.SENT.value,
        created_at=now - timedelta(days=31),
        encrypted_payload=None,
        payload_key_version=None,
    )
    pending_outbox = EmailOutbox(
        user_id=owner.id,
        recipient_email=owner.email,
        template_name="password_reset",
        status=EmailOutboxStatus.PENDING.value,
        created_at=now - timedelta(days=90),
        encrypted_payload="test-payload",
        payload_key_version=1,
    )
    db_session.add_all([expired_token, expired_outbox, pending_outbox])
    db_session.commit()

    counts = purge_expired_auth_data(db_session, settings=settings, now=now)
    assert counts == {"sessions": 3, "tokens": 1, "outbox": 1}
    assert db_session.scalar(select(AuthSession.id)) is None
    assert db_session.get(AccountActionToken, expired_token.id) is None
    assert db_session.get(EmailOutbox, expired_outbox.id) is None
    assert db_session.get(EmailOutbox, pending_outbox.id) is not None
