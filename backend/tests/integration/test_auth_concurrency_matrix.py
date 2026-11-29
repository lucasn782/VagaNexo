from __future__ import annotations

import base64
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event, Lock
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.exceptions import (
    AuthenticationRequiredError,
    InvalidActionTokenError,
    InvalidCredentialsError,
)
from app.auth.outbox import EmailOutboxService
from app.auth.rate_limit import InMemoryRateLimiter
from app.auth.security import hash_token, verify_password
from app.auth.service import AuthService
from app.auth.tokens import ActionTokenService
from app.core.config import Settings, get_settings
from app.models.account_action_token import AccountActionToken
from app.models.auth_session import AuthSession
from app.models.email_outbox import EmailOutbox
from app.models.enums import AccountStatus, ActionTokenPurpose, EmailOutboxStatus
from app.models.user import User


def _security_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    settings = get_settings().model_copy(
        update={"email_outbox_encryption_keys": SecretStr(f"1:{key}")}
    )
    monkeypatch.setattr("app.auth.service.get_settings", lambda: settings)
    monkeypatch.setattr("app.auth.service.dispatch_outbox_email", lambda _outbox_id: None)
    return settings


def _factory(test_engine: Engine):
    return sessionmaker(bind=test_engine, class_=Session, expire_on_commit=False)


def _reset_token(session: Session, user: User) -> str:
    _, raw = ActionTokenService.issue_token(
        session,
        user_id=user.id,
        purpose=ActionTokenPurpose.PASSWORD_RESET,
        ttl=timedelta(minutes=15),
    )
    session.commit()
    return raw


def test_login_racing_reset_cannot_leave_old_password_session_active(
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _security_settings(monkeypatch)
    owner = AuthService(db_session).create_user(
        email="race-login-reset@example.com", password="OldPassword123!"
    )
    raw_reset = _reset_token(db_session, owner)
    start = Barrier(2)
    factory = _factory(test_engine)

    def login() -> str:
        with factory() as session:
            start.wait(timeout=10)
            try:
                _, token, _ = AuthService(session, settings=settings).authenticate(
                    email=owner.email,
                    password="OldPassword123!",
                    client_ip="198.51.100.31",
                )
                return token
            except (InvalidCredentialsError, AuthenticationRequiredError):
                session.rollback()
                return "rejected"

    def reset() -> str:
        with factory() as session:
            start.wait(timeout=10)
            try:
                AuthService(session, settings=settings).reset_password(
                    raw_token=raw_reset,
                    new_password="NewPassword456!",
                    client_ip="198.51.100.32",
                )
                return "reset"
            except InvalidActionTokenError:
                session.rollback()
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        login_future = pool.submit(login)
        reset_future = pool.submit(reset)
        login_result, reset_result = (
            login_future.result(timeout=20),
            reset_future.result(timeout=20),
        )

    assert reset_result == "reset"
    db_session.expire_all()
    persisted = db_session.get(User, owner.id)
    assert persisted is not None and persisted.password_hash is not None
    assert verify_password(persisted.password_hash, "NewPassword456!")
    assert not verify_password(persisted.password_hash, "OldPassword123!")
    active_sessions = db_session.scalars(
        select(AuthSession).where(
            AuthSession.user_id == owner.id,
            AuthSession.revoked_at.is_(None),
        )
    ).all()
    assert active_sessions == []
    if login_result != "rejected":
        with pytest.raises(AuthenticationRequiredError):
            AuthService(db_session, settings=settings).get_active_session(login_result)


def test_login_racing_password_change_keeps_only_rotated_session(
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _security_settings(monkeypatch)
    service = AuthService(db_session, settings=settings)
    owner = service.create_user(email="race-login-change@example.com", password="OldPassword123!")
    _, current_raw, _ = service.authenticate(
        email=owner.email, password="OldPassword123!", client_ip="198.51.100.33"
    )
    current_id = db_session.scalar(
        select(AuthSession.id).where(AuthSession.token_hash == hash_token(current_raw))
    )
    assert current_id is not None
    start = Barrier(2)
    factory = _factory(test_engine)

    def login() -> str:
        with factory() as session:
            start.wait(timeout=10)
            try:
                _, token, _ = AuthService(session, settings=settings).authenticate(
                    email=owner.email,
                    password="OldPassword123!",
                    client_ip="198.51.100.34",
                )
                return token
            except InvalidCredentialsError:
                session.rollback()
                return "rejected"

    def change() -> str:
        with factory() as session:
            current = session.get(AuthSession, current_id)
            assert current is not None
            start.wait(timeout=10)
            try:
                token, _ = AuthService(session, settings=settings).change_password(
                    user_id=owner.id,
                    current_session=current,
                    current_password="OldPassword123!",
                    new_password="ChangedPassword456!",
                    ip_prefix=None,
                    user_agent_summary="matrix change",
                )
                return token
            except (InvalidCredentialsError, AuthenticationRequiredError):
                session.rollback()
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        login_future = pool.submit(login)
        change_future = pool.submit(change)
        login_result, changed_raw = (
            login_future.result(timeout=20),
            change_future.result(timeout=20),
        )

    assert changed_raw != "rejected"
    db_session.expire_all()
    persisted = db_session.get(User, owner.id)
    assert persisted is not None and persisted.password_hash is not None
    assert verify_password(persisted.password_hash, "ChangedPassword456!")
    active_sessions = db_session.scalars(
        select(AuthSession).where(
            AuthSession.user_id == owner.id,
            AuthSession.revoked_at.is_(None),
        )
    ).all()
    assert len(active_sessions) == 1
    assert active_sessions[0].token_hash == hash_token(changed_raw)
    if login_result != "rejected":
        with pytest.raises(AuthenticationRequiredError):
            AuthService(db_session, settings=settings).get_active_session(login_result)


@pytest.mark.parametrize("racing_operation", ["reset", "change"])
def test_password_rehash_race_cannot_overwrite_new_credential(
    racing_operation: str,
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _security_settings(monkeypatch)
    service = AuthService(db_session, settings=settings)
    owner = service.create_user(
        email=f"rehash-{racing_operation}@example.com", password="OldPassword123!"
    )
    _, current_raw, _ = service.authenticate(
        email=owner.email,
        password="OldPassword123!",
        client_ip=f"198.51.100.{35 if racing_operation == 'reset' else 36}",
    )
    current_id = db_session.scalar(
        select(AuthSession.id).where(AuthSession.token_hash == hash_token(current_raw))
    )
    assert current_id is not None
    raw_reset = _reset_token(db_session, owner) if racing_operation == "reset" else None
    verify_entered = Event()
    release_verify = Event()
    reset_started = Event()
    original_verify = verify_password
    verify_calls = 0
    verify_calls_lock = Lock()

    def paused_verify(password_hash: str, password: str) -> bool:
        nonlocal verify_calls
        with verify_calls_lock:
            verify_calls += 1
            pause = verify_calls == 1
        if pause:
            verify_entered.set()
            if not release_verify.wait(timeout=10):
                raise TimeoutError("timed out waiting to release login password verification")
        return original_verify(password_hash, password)

    monkeypatch.setattr("app.auth.service.verify_password", paused_verify)
    monkeypatch.setattr("app.auth.service.needs_rehash", lambda _password_hash: True)
    factory = _factory(test_engine)

    def rehash_login() -> str:
        with factory() as session:
            try:
                _, raw, _ = AuthService(session, settings=settings).authenticate(
                    email=owner.email,
                    password="OldPassword123!",
                    client_ip="198.51.100.37",
                )
                return raw
            except InvalidCredentialsError:
                session.rollback()
                return "rejected"

    def update_password() -> None:
        if racing_operation == "reset":
            assert raw_reset is not None
            with factory() as session:
                reset_started.set()
                AuthService(session, settings=settings).reset_password(
                    raw_token=raw_reset,
                    new_password="FinalPassword789!",
                    client_ip="198.51.100.38",
                )
            return
        with factory() as session:
            current = session.get(AuthSession, current_id)
            assert current is not None
            reset_started.set()
            AuthService(session, settings=settings).change_password(
                user_id=owner.id,
                current_session=current,
                current_password="OldPassword123!",
                new_password="FinalPassword789!",
                ip_prefix=None,
                user_agent_summary="matrix rehash",
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        login_future = pool.submit(rehash_login)
        assert verify_entered.wait(timeout=10)
        update_future = pool.submit(update_password)
        assert reset_started.wait(timeout=10)
        release_verify.set()
        login_result = login_future.result(timeout=20)
        update_future.result(timeout=20)

    db_session.expire_all()
    persisted = db_session.get(User, owner.id)
    assert persisted is not None and persisted.password_hash is not None
    assert verify_password(persisted.password_hash, "FinalPassword789!")
    assert not verify_password(persisted.password_hash, "OldPassword123!")
    if login_result != "rejected":
        with pytest.raises(AuthenticationRequiredError):
            AuthService(db_session, settings=settings).get_active_session(login_result)


def test_two_password_resets_consume_token_once(
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _security_settings(monkeypatch)
    service = AuthService(db_session, settings=settings)
    owner = service.create_user(email="two-resets@example.com", password="OldPassword123!")
    raw_token = _reset_token(db_session, owner)
    start = Barrier(2)
    factory = _factory(test_engine)
    choices = ("ResetPassword456!", "ResetPassword789!")

    def reset(password: str) -> str:
        with factory() as session:
            start.wait(timeout=10)
            try:
                AuthService(session, settings=settings).reset_password(
                    raw_token=raw_token,
                    new_password=password,
                    client_ip="198.51.100.40",
                )
                return password
            except InvalidActionTokenError:
                session.rollback()
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(reset, choices))
    assert sum(outcome != "rejected" for outcome in outcomes) == 1
    winner = next(outcome for outcome in outcomes if outcome != "rejected")
    db_session.expire_all()
    persisted = db_session.get(User, owner.id)
    assert persisted is not None and persisted.password_hash is not None
    assert verify_password(persisted.password_hash, winner)
    assert (
        db_session.scalar(
            select(AccountActionToken.consumed_at).where(
                AccountActionToken.token_hash == hash_token(raw_token)
            )
        )
        is not None
    )


def test_concurrent_duplicate_registration_creates_one_pending_account_and_message(
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _security_settings(monkeypatch).model_copy(
        update={"auth_public_registration_enabled": True}
    )
    email = f"duplicate-register-{secrets.token_hex(8)}@example.com"
    factory = _factory(test_engine)
    start = Barrier(2)

    def register(index: int) -> str | None:
        with factory() as session:
            start.wait(timeout=10)
            result = AuthService(
                session,
                settings=settings,
                rate_limiter=InMemoryRateLimiter(),
            ).register_public_user(
                email=email,
                client_ip=f"198.51.100.{index + 60}",
            )
            return str(result) if result else None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(register, range(2)))
    assert sum(result is not None for result in results) == 1
    owner = db_session.scalar(select(User).where(User.email == email))
    assert owner is not None
    assert owner.status == AccountStatus.PENDING_VERIFICATION.value
    assert owner.password_hash is None
    active_tokens = db_session.scalars(
        select(AccountActionToken).where(
            AccountActionToken.user_id == owner.id,
            AccountActionToken.purpose == ActionTokenPurpose.EMAIL_VERIFICATION.value,
            AccountActionToken.revoked_at.is_(None),
            AccountActionToken.consumed_at.is_(None),
        )
    ).all()
    assert len(active_tokens) == 1
    assert (
        db_session.scalar(
            select(EmailOutbox.id).where(
                EmailOutbox.user_id == owner.id,
                EmailOutbox.template_name == "email_verification",
            )
        )
        is not None
    )


@pytest.mark.parametrize("status", [AccountStatus.SUSPENDED, AccountStatus.DISABLED])
def test_reset_racing_account_deactivation_never_reactivates_user(
    status: AccountStatus,
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _security_settings(monkeypatch)
    service = AuthService(db_session, settings=settings)
    owner = service.create_user(
        email=f"reset-{status.value}@example.com", password="OldPassword123!"
    )
    raw_token = _reset_token(db_session, owner)
    start = Barrier(2)
    factory = _factory(test_engine)

    def reset() -> str:
        with factory() as session:
            start.wait(timeout=10)
            try:
                AuthService(session, settings=settings).reset_password(
                    raw_token=raw_token,
                    new_password="NewPassword456!",
                    client_ip="198.51.100.41",
                )
                return "reset"
            except InvalidActionTokenError:
                session.rollback()
                return "rejected"

    def deactivate() -> str:
        with factory() as session:
            start.wait(timeout=10)
            locked = session.scalar(select(User).where(User.id == owner.id).with_for_update())
            assert locked is not None
            locked.set_status(status)
            session.commit()
            return "deactivated"

    with ThreadPoolExecutor(max_workers=2) as pool:
        reset_future = pool.submit(reset)
        deactivate_future = pool.submit(deactivate)
        reset_result = reset_future.result(timeout=20)
        deactivate_future.result(timeout=20)
    assert reset_result in {"reset", "rejected"}
    db_session.expire_all()
    persisted = db_session.get(User, owner.id)
    assert persisted is not None
    assert persisted.status == status.value
    assert persisted.is_active is False
    assert (
        db_session.scalar(
            select(AuthSession.id).where(
                AuthSession.user_id == owner.id,
                AuthSession.revoked_at.is_(None),
            )
        )
        is None
    )


def test_email_verification_racing_resend_never_accepts_revoked_token(
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _security_settings(monkeypatch)
    email = f"verify-resend-{secrets.token_hex(8)}@example.com"
    owner = User(
        email=email,
        password_hash=None,
        status=AccountStatus.PENDING_VERIFICATION.value,
        is_active=False,
    )
    db_session.add(owner)
    db_session.flush()
    _, old_token = ActionTokenService.issue_token(
        db_session,
        user_id=owner.id,
        purpose=ActionTokenPurpose.EMAIL_VERIFICATION,
        ttl=timedelta(hours=1),
    )
    db_session.commit()
    start = Barrier(2)
    factory = _factory(test_engine)

    def verify() -> str:
        with factory() as session:
            start.wait(timeout=10)
            try:
                AuthService(session, settings=settings).verify_email(
                    raw_token=old_token,
                    new_password="VerifiedPassword123!",
                    client_ip=f"198.51.100.{secrets.randbelow(200) + 20}",
                )
                return "verified"
            except InvalidActionTokenError:
                session.rollback()
                return "rejected"

    def resend() -> str:
        with factory() as session:
            start.wait(timeout=10)
            result = AuthService(session, settings=settings).resend_verification(
                email=owner.email,
                client_ip=f"198.51.100.{secrets.randbelow(200) + 20}",
            )
            return "resent" if result else "not_pending"

    with ThreadPoolExecutor(max_workers=2) as pool:
        verify_future = pool.submit(verify)
        resend_future = pool.submit(resend)
        verify_result = verify_future.result(timeout=20)
        resend_result = resend_future.result(timeout=20)

    db_session.expire_all()
    persisted = db_session.get(User, owner.id)
    assert persisted is not None
    old_row = db_session.scalar(
        select(AccountActionToken).where(AccountActionToken.token_hash == hash_token(old_token))
    )
    assert old_row is not None
    if verify_result == "verified":
        assert persisted.status == AccountStatus.ACTIVE.value
        assert old_row.consumed_at is not None
        assert resend_result == "not_pending"
    else:
        assert persisted.status == AccountStatus.PENDING_VERIFICATION.value
        assert old_row.revoked_at is not None
        assert resend_result == "resent"
        active_tokens = db_session.scalars(
            select(AccountActionToken).where(
                AccountActionToken.user_id == owner.id,
                AccountActionToken.purpose == ActionTokenPurpose.EMAIL_VERIFICATION.value,
                AccountActionToken.consumed_at.is_(None),
                AccountActionToken.revoked_at.is_(None),
            )
        ).all()
        assert len(active_tokens) == 1


def test_email_verification_racing_suspension_never_leaves_account_active(
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _security_settings(monkeypatch)
    owner = User(
        email="verify-suspend-race@example.com",
        password_hash="$argon2id$legacy-pending-hash",
        status=AccountStatus.PENDING_VERIFICATION.value,
        is_active=False,
    )
    db_session.add(owner)
    db_session.flush()
    _, raw_token = ActionTokenService.issue_token(
        db_session,
        user_id=owner.id,
        purpose=ActionTokenPurpose.EMAIL_VERIFICATION,
        ttl=timedelta(hours=1),
    )
    db_session.commit()
    start = Barrier(2)
    factory = _factory(test_engine)

    def verify() -> str:
        with factory() as session:
            start.wait(timeout=10)
            try:
                AuthService(session, settings=settings).verify_email(
                    raw_token=raw_token,
                    new_password="VerifiedPassword123!",
                    client_ip="198.51.100.44",
                )
                return "verified"
            except InvalidActionTokenError:
                session.rollback()
                return "rejected"

    def suspend() -> None:
        with factory() as session:
            start.wait(timeout=10)
            locked = session.scalar(select(User).where(User.id == owner.id).with_for_update())
            assert locked is not None
            locked.set_status(AccountStatus.SUSPENDED)
            session.commit()

    with ThreadPoolExecutor(max_workers=2) as pool:
        verify_future = pool.submit(verify)
        suspend_future = pool.submit(suspend)
        result = verify_future.result(timeout=20)
        suspend_future.result(timeout=20)
    assert result in {"verified", "rejected"}
    db_session.expire_all()
    persisted = db_session.get(User, owner.id)
    assert persisted is not None
    assert persisted.status == AccountStatus.SUSPENDED.value
    assert persisted.is_active is False


def test_revocation_racing_last_seen_update_never_reactivates_session(
    db_session: Session,
    test_engine: Engine,
) -> None:
    service = AuthService(db_session, rate_limiter=InMemoryRateLimiter())
    owner = service.create_user(email="revoke-touch-race@example.com", password="SeenPassword123!")
    _, raw_token, _ = service.authenticate(
        email=owner.email, password="SeenPassword123!", client_ip="198.51.100.45"
    )
    session_id = db_session.scalar(
        select(AuthSession.id).where(AuthSession.token_hash == hash_token(raw_token))
    )
    assert session_id is not None
    auth_session = db_session.get(AuthSession, session_id)
    assert auth_session is not None
    auth_session.last_seen_at = datetime.now(UTC) - timedelta(hours=1)
    db_session.commit()
    start = Barrier(2)
    factory = _factory(test_engine)

    def touch() -> str:
        with factory() as session:
            start.wait(timeout=10)
            try:
                AuthService(session).get_active_session(raw_token)
                return "accepted"
            except AuthenticationRequiredError:
                return "rejected"

    def revoke() -> None:
        with factory() as session:
            start.wait(timeout=10)
            session.execute(
                AuthSession.__table__.update()
                .where(AuthSession.id == session_id, AuthSession.revoked_at.is_(None))
                .values(revoked_at=datetime.now(UTC))
            )
            session.commit()

    with ThreadPoolExecutor(max_workers=2) as pool:
        touch_future = pool.submit(touch)
        revoke_future = pool.submit(revoke)
        result = touch_future.result(timeout=20)
        revoke_future.result(timeout=20)
    assert result in {"accepted", "rejected"}
    db_session.expire_all()
    persisted = db_session.get(AuthSession, session_id)
    assert persisted is not None and persisted.revoked_at is not None
    with pytest.raises(AuthenticationRequiredError):
        AuthService(db_session).get_active_session(raw_token)


def test_failed_after_flush_rolls_back_reset_token_credential_and_notification(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy import event

    settings = _security_settings(monkeypatch)
    service = AuthService(db_session, settings=settings)
    owner = service.create_user(email="reset-rollback@example.com", password="OldPassword123!")
    raw_token = _reset_token(db_session, owner)
    original_hash = owner.password_hash
    raised = False

    def fail_once(_session: Session, _flush_context) -> None:
        nonlocal raised
        if not raised:
            raised = True
            raise RuntimeError("simulated post-flush failure")

    event.listen(Session, "after_flush", fail_once)
    try:
        with pytest.raises(RuntimeError, match="simulated post-flush failure"):
            service.reset_password(
                raw_token=raw_token,
                new_password="NewPassword456!",
                client_ip="198.51.100.46",
            )
    finally:
        event.remove(Session, "after_flush", fail_once)
        db_session.rollback()

    db_session.expire_all()
    persisted = db_session.get(User, owner.id)
    token = db_session.scalar(
        select(AccountActionToken).where(AccountActionToken.token_hash == hash_token(raw_token))
    )
    assert persisted is not None and persisted.password_hash == original_hash
    assert token is not None and token.consumed_at is None
    assert db_session.scalar(select(AuthSession.id).where(AuthSession.user_id == owner.id)) is None
    assert (
        db_session.scalar(
            select(AccountActionToken.id).where(
                AccountActionToken.user_id == owner.id,
                AccountActionToken.purpose == ActionTokenPurpose.PASSWORD_RESET.value,
                AccountActionToken.revoked_at.is_not(None),
            )
        )
        is None
    )
    assert (
        db_session.scalar(
            select(EmailOutbox.id).where(
                EmailOutbox.user_id == owner.id,
                EmailOutbox.template_name == "password_changed",
            )
        )
        is None
    )


def test_broker_failure_after_reset_commit_keeps_durable_outbox(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _security_settings(monkeypatch)
    service = AuthService(db_session, settings=settings)
    owner = service.create_user(
        email="reset-broker-failure@example.com", password="OldPassword123!"
    )
    raw_token = _reset_token(db_session, owner)

    def fail_dispatch(_outbox_id) -> None:
        raise RuntimeError("simulated broker outage")

    monkeypatch.setattr("app.auth.service.dispatch_outbox_email", fail_dispatch)
    with pytest.raises(RuntimeError, match="simulated broker outage"):
        service.reset_password(
            raw_token=raw_token,
            new_password="NewPassword456!",
            client_ip="198.51.100.47",
        )

    db_session.expire_all()
    persisted = db_session.get(User, owner.id)
    token = db_session.scalar(
        select(AccountActionToken).where(AccountActionToken.token_hash == hash_token(raw_token))
    )
    notice = db_session.scalar(
        select(EmailOutbox).where(
            EmailOutbox.user_id == owner.id,
            EmailOutbox.template_name == "password_changed",
        )
    )
    assert persisted is not None and persisted.password_hash is not None
    assert verify_password(persisted.password_hash, "NewPassword456!")
    assert token is not None and token.consumed_at is not None
    assert notice is not None and notice.status == EmailOutboxStatus.PENDING.value


def test_retention_cleanup_racing_outbox_claim_preserves_winning_claim(
    db_session: Session,
    test_engine: Engine,
) -> None:
    from app.auth.maintenance import purge_expired_auth_data

    settings = get_settings().model_copy(
        update={
            "auth_email_outbox_retention_days": 30,
            "auth_cleanup_batch_size": 10,
        }
    )
    owner = AuthService(db_session).create_user(
        email="cleanup-claim-race@example.com", password="CleanupPassword123!"
    )
    now = datetime.now(UTC)
    entry = EmailOutbox(
        user_id=owner.id,
        recipient_email=owner.email,
        template_name="password_changed",
        status=EmailOutboxStatus.PENDING.value,
        attempts=1,
        created_at=now - timedelta(days=31),
        encrypted_payload=None,
        payload_key_version=None,
    )
    db_session.add(entry)
    db_session.commit()
    start = Barrier(2)
    factory = _factory(test_engine)

    def cleanup() -> int:
        with factory() as session:
            start.wait(timeout=10)
            return purge_expired_auth_data(session, settings=settings, now=now)["outbox"]

    def claim() -> str:
        with factory() as session:
            start.wait(timeout=10)
            claimed = EmailOutboxService.claim_message(
                session, outbox_id=entry.id, settings=settings
            )
            return "claimed" if claimed is not None else "not_claimable"

    with ThreadPoolExecutor(max_workers=2) as pool:
        cleanup_future = pool.submit(cleanup)
        claim_future = pool.submit(claim)
        deleted = cleanup_future.result(timeout=20)
        claim_result = claim_future.result(timeout=20)
    db_session.expire_all()
    persisted = db_session.get(EmailOutbox, entry.id)
    assert deleted == 0
    assert claim_result == "claimed"
    assert persisted is not None and persisted.status == EmailOutboxStatus.SENDING.value


def test_two_retention_workers_delete_an_expired_row_only_once(
    db_session: Session,
    test_engine: Engine,
) -> None:
    from app.auth.maintenance import purge_expired_auth_data

    settings = get_settings().model_copy(
        update={"auth_session_retention_days": 30, "auth_cleanup_batch_size": 1}
    )
    owner = AuthService(db_session).create_user(
        email="two-cleaners@example.com", password="CleanupPassword123!"
    )
    now = datetime.now(UTC)
    expired = AuthSession(
        user_id=owner.id,
        token_hash="1" * 64,
        csrf_token_hash="2" * 64,
        created_at=now - timedelta(days=90),
        last_seen_at=now - timedelta(days=90),
        expires_at=now - timedelta(days=31),
    )
    db_session.add(expired)
    db_session.commit()
    expired_id = expired.id
    factory = _factory(test_engine)
    start = Barrier(2)

    def cleanup() -> int:
        with factory() as session:
            start.wait(timeout=10)
            return purge_expired_auth_data(session, settings=settings, now=now)["sessions"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        counts = list(pool.map(lambda _index: cleanup(), range(2)))
    assert sum(counts) == 1
    db_session.expire_all()
    assert db_session.get(AuthSession, expired_id) is None


def test_retention_cleanup_racing_token_consumption_preserves_valid_token(
    db_session: Session,
    test_engine: Engine,
) -> None:
    from app.auth.maintenance import purge_expired_auth_data

    settings = get_settings().model_copy(
        update={"auth_action_token_retention_days": 30, "auth_cleanup_batch_size": 10}
    )
    owner = AuthService(db_session).create_user(
        email="cleanup-token-race@example.com", password="TokenPassword123!"
    )
    _, raw_token = ActionTokenService.issue_token(
        db_session,
        user_id=owner.id,
        purpose=ActionTokenPurpose.PASSWORD_RESET,
        ttl=timedelta(days=180),
    )
    db_session.commit()
    factory = _factory(test_engine)
    start = Barrier(2)
    now = datetime.now(UTC)

    def cleanup() -> int:
        with factory() as session:
            start.wait(timeout=10)
            return purge_expired_auth_data(session, settings=settings, now=now)["tokens"]

    def consume() -> str:
        with factory() as session:
            start.wait(timeout=10)
            try:
                ActionTokenService.consume_token(
                    session,
                    raw_token=raw_token,
                    purpose=ActionTokenPurpose.PASSWORD_RESET,
                )
                session.commit()
                return "consumed"
            except InvalidActionTokenError:
                session.rollback()
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        cleanup_future = pool.submit(cleanup)
        consume_future = pool.submit(consume)
        deleted = cleanup_future.result(timeout=20)
        outcome = consume_future.result(timeout=20)
    assert deleted == 0
    assert outcome == "consumed"
    db_session.expire_all()
    persisted = db_session.scalar(
        select(AccountActionToken).where(AccountActionToken.token_hash == hash_token(raw_token))
    )
    assert persisted is not None and persisted.consumed_at is not None


def test_retention_cleanup_racing_session_revocation_preserves_record(
    db_session: Session,
    test_engine: Engine,
) -> None:
    from app.auth.maintenance import purge_expired_auth_data

    settings = get_settings().model_copy(
        update={"auth_session_retention_days": 30, "auth_cleanup_batch_size": 10}
    )
    owner = AuthService(db_session).create_user(
        email="cleanup-session-race@example.com", password="SessionPassword123!"
    )
    now = datetime.now(UTC)
    record = AuthSession(
        user_id=owner.id,
        token_hash="3" * 64,
        csrf_token_hash="4" * 64,
        created_at=now - timedelta(days=90),
        last_seen_at=now - timedelta(days=90),
        expires_at=now + timedelta(days=1),
    )
    db_session.add(record)
    db_session.commit()
    factory = _factory(test_engine)
    start = Barrier(2)

    def cleanup() -> int:
        with factory() as session:
            start.wait(timeout=10)
            return purge_expired_auth_data(session, settings=settings, now=now)["sessions"]

    def revoke() -> None:
        with factory() as session:
            start.wait(timeout=10)
            session.execute(
                AuthSession.__table__.update()
                .where(AuthSession.id == record.id, AuthSession.revoked_at.is_(None))
                .values(revoked_at=datetime.now(UTC))
            )
            session.commit()

    with ThreadPoolExecutor(max_workers=2) as pool:
        cleanup_future = pool.submit(cleanup)
        revoke_future = pool.submit(revoke)
        assert cleanup_future.result(timeout=20) == 0
        revoke_future.result(timeout=20)
    db_session.expire_all()
    persisted = db_session.get(AuthSession, record.id)
    assert persisted is not None and persisted.revoked_at is not None


def test_retention_cleanup_racing_expired_lease_recovery_preserves_claim(
    db_session: Session,
    test_engine: Engine,
) -> None:
    from app.auth.maintenance import purge_expired_auth_data

    settings = get_settings().model_copy(
        update={
            "auth_email_outbox_retention_days": 30,
            "email_outbox_lease_seconds": 60,
            "auth_cleanup_batch_size": 10,
        }
    )
    owner = AuthService(db_session).create_user(
        email="cleanup-lease-race@example.com", password="LeasePassword123!"
    )
    now = datetime.now(UTC)
    entry = EmailOutbox(
        user_id=owner.id,
        recipient_email=owner.email,
        template_name="password_changed",
        status=EmailOutboxStatus.SENDING.value,
        attempts=1,
        created_at=now - timedelta(days=90),
        encrypted_payload=None,
        payload_key_version=None,
        locked_at=now - timedelta(minutes=2),
        lock_expires_at=now - timedelta(minutes=1),
        claim_token=uuid4(),
    )
    db_session.add(entry)
    db_session.commit()
    old_claim = entry.claim_token
    factory = _factory(test_engine)
    start = Barrier(2)

    def cleanup() -> int:
        with factory() as session:
            start.wait(timeout=10)
            return purge_expired_auth_data(session, settings=settings, now=now)["outbox"]

    def reclaim() -> str | None:
        with factory() as session:
            start.wait(timeout=10)
            claimed = EmailOutboxService.claim_message(
                session, outbox_id=entry.id, settings=settings
            )
            return str(claimed.claim_token) if claimed and claimed.claim_token else None

    with ThreadPoolExecutor(max_workers=2) as pool:
        cleanup_future = pool.submit(cleanup)
        reclaim_future = pool.submit(reclaim)
        assert cleanup_future.result(timeout=20) == 0
        new_claim = reclaim_future.result(timeout=20)
    assert new_claim is not None and new_claim != str(old_claim)
    db_session.expire_all()
    persisted = db_session.get(EmailOutbox, entry.id)
    assert persisted is not None
    assert persisted.status == EmailOutboxStatus.SENDING.value
    assert str(persisted.claim_token) == new_claim
