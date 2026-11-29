import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pyotp
import pytest
from redis import Redis
from sqlalchemy import Engine, event, func, select, text
from sqlalchemy.orm import Session

from app.auth.exceptions import AuthError, AuthenticationRequiredError, MfaRequired
from app.auth.maintenance import purge_expired_mfa_data
from app.auth.mfa import MfaService
from app.auth.rate_limit import InMemoryRateLimiter, RedisLoginRateLimiter
from app.auth.security import hash_token
from app.auth.service import AuthService
from app.auth.tokens import ActionTokenService
from app.core.config import Settings, get_settings
from app.models.auth_session import AuthSession
from app.models.email_outbox import EmailOutbox
from app.models.enums import AccountStatus, ActionTokenPurpose
from app.models.mfa import MfaChallenge, MfaCredential, MfaEnrollment, MfaRecoveryCode
from app.models.user import User

PASSWORD = "CorrectPassword123!"
NEW_PASSWORD = "UpdatedPassword456!"
CLOCK = datetime.now(UTC).replace(microsecond=0)


@dataclass
class Case:
    user_id: UUID
    email: str
    session_id: UUID
    token: str
    csrf: str
    enrollment_id: UUID
    secret: str
    settings: Settings
    limiter: InMemoryRateLimiter
    codes: list[str]

    def service(self, db: Session) -> MfaService:
        return MfaService(AuthService(db, settings=self.settings, rate_limiter=self.limiter))

    def otp(self, offset: int = 0) -> str:
        return pyotp.TOTP(self.secret).generate_otp(int(CLOCK.timestamp()) // 30 + offset)

    def current(self, db: Session) -> AuthSession:
        row = db.get(AuthSession, self.session_id)
        assert row is not None
        return row

    def challenge(self, db: Session, password: str = PASSWORD) -> str:
        with pytest.raises(MfaRequired) as exc:
            self.service(db).auth.authenticate(
                email=self.email, password=password, client_ip="fixture"
            )
        return exc.value.token

    def activate(self, db: Session) -> None:
        self.token, self.csrf, self.codes = self.service(db).confirm(
            self.current(db),
            self.user_id,
            self.enrollment_id,
            self.otp(-1),
            "fixture",
        )

    def reset_token(self, db: Session) -> str:
        _, raw = ActionTokenService.issue_token(
            db,
            user_id=self.user_id,
            purpose=ActionTokenPurpose.PASSWORD_RESET,
            ttl=timedelta(minutes=5),
        )
        db.commit()
        return raw


@pytest.fixture
def setup_case(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> Case:
    key = base64.urlsafe_b64encode(bytes(range(32))).decode()
    settings = Settings(
        auth_mfa_encryption_keys=f"1:{key}", email_outbox_encryption_keys=f"1:{key}"
    )
    monkeypatch.setattr("app.auth.mfa.utcnow", lambda: CLOCK)
    monkeypatch.setattr("app.auth.mfa.dispatch_outbox_email", lambda _outbox: None)
    monkeypatch.setattr("app.auth.service.dispatch_outbox_email", lambda _outbox: None)
    monkeypatch.setattr("app.auth.service.get_settings", lambda: settings)
    limiter = InMemoryRateLimiter(max_attempts=50)
    auth = AuthService(db_session, settings=settings, rate_limiter=limiter)
    user = auth.create_user(email="mfa@example.com", password=PASSWORD)
    _, token, csrf = auth.authenticate(email=user.email, password=PASSWORD, client_ip="fixture")
    session_id = db_session.scalar(
        select(AuthSession.id).where(AuthSession.token_hash == hash_token(token))
    )
    session = db_session.get(AuthSession, session_id)
    assert session is not None
    eid, secret, uri, qr = MfaService(auth).start(session, user.id, PASSWORD, "fixture")
    assert uri.startswith("otpauth://totp/") and base64.b64decode(qr).startswith(b"\x89PNG")
    return Case(user.id, user.email, session.id, token, csrf, eid, secret, settings, limiter, [])


@pytest.fixture
def active_case(setup_case: Case, db_session: Session) -> Case:
    setup_case.activate(db_session)
    return setup_case


def test_http_challenge_cookie_and_no_early_session(
    setup_case: Case,
    db_session: Session,
    unauthenticated_client,
) -> None:
    case = setup_case
    client = unauthenticated_client
    client.cookies.set(case.settings.auth_session_cookie_name, case.token)
    csrf = {"X-CSRF-Token": case.csrf}
    confirm = "/api/v1/auth/mfa/enrollment/confirm"
    before = db_session.scalar(select(func.count(AuthSession.id)))
    assert (
        client.post(
            confirm, json={"enrollment_id": str(case.enrollment_id), "code": case.otp(-1)}
        ).status_code
        == 403
    )
    confirmed = client.post(
        confirm,
        headers=csrf,
        json={
            "enrollment_id": str(case.enrollment_id),
            "code": case.otp(-1),
        },
    )
    assert confirmed.status_code == 200, confirmed.json()
    assert confirmed.headers["cache-control"] == "no-store"
    assert len(confirmed.json()["recovery_codes"]) == 10
    report = client.get("/api/v1/auth/mfa/status").json()
    assert set(report) == {"enabled", "method", "enabled_at", "recovery_codes_remaining"}
    assert report["recovery_codes_remaining"] == 10
    login = client.post("/api/v1/auth/login", json={"email": case.email, "password": PASSWORD})
    assert login.status_code == 200 and set(login.json()) == {"status", "expires_in", "methods"}
    assert login.json()["status"] == "mfa_required"
    cookies = login.headers.get_list("set-cookie")
    challenge_cookie = next(c for c in cookies if c.startswith("vaganexo_mfa_challenge="))
    assert all(item in challenge_cookie for item in ("HttpOnly", "SameSite=strict", "Max-Age=300"))
    client.cookies.delete(case.settings.auth_session_cookie_name)
    assert client.get("/api/v1/auth/me").status_code == 401
    assert db_session.scalar(select(func.count(AuthSession.id))) == before
    verify = "/api/v1/auth/mfa/challenge/verify"
    body = {"method": "totp", "code": case.otp()}
    assert client.post(verify, json=body).status_code == 403
    headers = {"X-MFA-Request": "1"}
    assert (
        client.post(
            verify, json=body, headers={**headers, "Origin": "https://invalid.example"}
        ).status_code
        == 403
    )
    invalid = client.post(verify, json={**body, "code": case.otp(-1)}, headers=headers)
    assert invalid.status_code == 400
    verified = client.post(verify, json=body, headers=headers)
    assert verified.status_code == 200 and verified.json()["user"]["id"] == str(case.user_id)
    assert client.get("/api/v1/auth/me").status_code == 200
    assert db_session.scalar(select(func.count(AuthSession.id))) == before + 1


def test_auth_validation_errors_redact_credentials_and_mfa_material(
    client,
) -> None:
    secret_values = {
        "login-password-sentinel": (
            "/api/v1/auth/login",
            {"email": "a@example.com", "password": "login-password-sentinel" * 20},
        ),
        "reset-token-sentinel": (
            "/api/v1/auth/reset-password",
            {"token": "reset-token-sentinel" * 40, "new_password": PASSWORD},
        ),
        "change-password-sentinel": (
            "/api/v1/auth/change-password",
            {
                "current_password": "change-password-sentinel",
                "new_password": "short",
            },
        ),
        "totp-sentinel": (
            "/api/v1/auth/mfa/challenge/verify",
            {"method": "totp", "code": {"sentinel": "totp-sentinel"}},
        ),
    }
    for sentinel, (path, payload) in secret_values.items():
        response = client.post(path, json=payload)
        assert response.status_code == 422
        assert sentinel not in response.text
        assert response.headers["cache-control"] == "no-store"


def test_password_change_rechecks_expiration_after_session_lock(
    active_case: Case, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = active_case
    current = case.current(db_session)
    current.expires_at = CLOCK + timedelta(seconds=5)
    db_session.commit()
    instants = iter((CLOCK, CLOCK + timedelta(seconds=6)))
    monkeypatch.setattr("app.auth.service._utcnow", lambda: next(instants))

    with pytest.raises(AuthenticationRequiredError):
        AuthService(db_session, settings=case.settings, rate_limiter=case.limiter).change_password(
            user_id=case.user_id,
            current_session=current,
            current_password=PASSWORD,
            new_password=NEW_PASSWORD,
            ip_prefix=None,
            user_agent_summary=None,
        )


def test_recovery_reset_and_outbox(active_case: Case, db_session: Session) -> None:
    c = active_case
    service = c.service(db_session)
    raw = c.challenge(db_session)
    _, session, _ = service.verify(raw, "recovery_code", c.codes[0].upper(), "ip", None, None)
    assert service.auth.get_active_session(session)[1].id == c.user_id
    stale = c.challenge(db_session)
    service.auth.reset_password(
        raw_token=c.reset_token(db_session), new_password=NEW_PASSWORD, client_ip="ip"
    )
    with pytest.raises(AuthError):
        service.verify(stale, "recovery_code", c.codes[1], "ip", None, None)
    db_session.rollback()
    fresh = c.challenge(db_session, NEW_PASSWORD)
    with pytest.raises(AuthError):
        service.verify(fresh, "recovery_code", c.codes[0], "ip", None, None)
    _, fresh_session, _ = service.verify(fresh, "recovery_code", c.codes[1], "ip", None, None)
    assert service.auth.get_active_session(fresh_session)[1].id == c.user_id
    assert service.status(c.user_id)[1] == 8
    assert (
        db_session.scalars(select(EmailOutbox.template_name)).all().count("mfa_recovery_used") == 2
    )


def test_http_management_reauth_and_logout(setup_case: Case, unauthenticated_client) -> None:
    case = setup_case
    client = unauthenticated_client
    client.cookies.set(
        case.settings.auth_session_cookie_name, case.token, domain="testserver.local"
    )
    prefix = "/api/v1/auth/mfa"
    csrf = {"X-CSRF-Token": case.csrf}
    start = prefix + "/enrollment/start"
    assert client.post(start, json={"current_password": "wrong"}, headers=csrf).status_code == 401
    enrollment = client.post(start, json={"current_password": PASSWORD}, headers=csrf)
    assert enrollment.status_code == 200
    assert enrollment.headers["referrer-policy"] == "no-referrer"
    data = enrollment.json()
    assert data["provisioning_uri"].startswith("otpauth://totp/")
    payload = {"enrollment_id": data["enrollment_id"]}
    assert client.post(prefix + "/enrollment/cancel", json=payload, headers=csrf).status_code == 204
    confirm = prefix + "/enrollment/confirm"
    assert client.post(confirm, json={**payload, "code": "123456"}, headers=csrf).status_code == 400
    malformed = client.post(confirm, json={**payload, "code": "do-not-reflect"}, headers=csrf)
    assert malformed.status_code == 422 and "do-not-reflect" not in malformed.text
    data = client.post(start, json={"current_password": PASSWORD}, headers=csrf).json()
    totp = pyotp.TOTP(data["manual_key"])
    step = int(CLOCK.timestamp()) // 30
    activation = client.post(
        confirm,
        headers=csrf,
        json={
            "enrollment_id": data["enrollment_id"],
            "code": totp.generate_otp(step - 1),
        },
    )
    assert activation.status_code == 200
    csrf = {"X-CSRF-Token": activation.json()["csrf_token"]}
    old_code = activation.json()["recovery_codes"][0]
    proof = {"method": "recovery_code", "code": old_code, "current_password": "wrong"}
    turn_off = prefix + "/disable"
    assert client.post(turn_off, json=proof, headers=csrf).status_code == 401
    regenerated = client.post(
        prefix + "/recovery-codes/regenerate",
        headers=csrf,
        json={
            "method": "totp",
            "code": totp.generate_otp(step),
            "current_password": PASSWORD,
        },
    )
    assert regenerated.status_code == 200
    csrf = {"X-CSRF-Token": regenerated.json()["csrf_token"]}
    proof["current_password"] = PASSWORD
    assert client.post(turn_off, json=proof, headers=csrf).status_code == 400
    new_code = regenerated.json()["recovery_codes"][0]
    assert client.post(turn_off, json={**proof, "code": new_code}, headers=csrf).status_code == 200
    assert client.get(prefix + "/status").json()["enabled"] is False


def test_pending_logout_invalidates_cookie_server_side(
    active_case: Case, unauthenticated_client
) -> None:
    client = unauthenticated_client
    login = client.post(
        "/api/v1/auth/login", json={"email": active_case.email, "password": PASSWORD}
    )
    assert login.json()["status"] == "mfa_required"
    name = "vaganexo_mfa_challenge"
    raw = client.cookies.get(name)
    assert raw is not None
    headers = {"X-MFA-Request": "1"}
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    client.cookies.set(name, raw)
    stale = client.post(
        "/api/v1/auth/mfa/challenge/verify",
        headers=headers,
        json={"method": "totp", "code": active_case.otp()},
    )
    assert stale.status_code == 400


@pytest.mark.parametrize("mutation", ["pending", "reset_required"])
def test_ineligible_account_challenge(
    active_case: Case, db_session: Session, mutation: str
) -> None:
    c = active_case
    pending = c.challenge(db_session)
    user = db_session.get(User, c.user_id)
    assert user is not None
    if mutation == "pending":
        user.set_status(AccountStatus.PENDING_VERIFICATION)
    else:
        user.password_reset_required = True
    db_session.commit()
    with pytest.raises(AuthError):
        c.service(db_session).verify(pending, "totp", c.otp(), "ip", None, None)
    assert db_session.scalar(select(func.count(AuthSession.id))) == 1


@pytest.mark.parametrize("factor", ["totp", "recovery_code"])
def test_failed_session_commit_restores_replay_state_and_challenge(
    factor,
    active_case: Case,
    db_session: Session,
) -> None:
    c = active_case
    pending = c.challenge(db_session)
    code = c.otp() if factor == "totp" else c.codes[0]

    def fail(_session, _context) -> None:
        raise RuntimeError("rollback MFA verification")

    with pytest.raises(RuntimeError, match="rollback MFA verification"):
        event.listen(db_session, "after_flush", fail, once=True)
        c.service(db_session).verify(pending, factor, code, "fixture", None, None)
    db_session.rollback()
    assert db_session.scalar(select(func.count(AuthSession.id))) == 1
    assert db_session.scalar(select(MfaChallenge.consumed_at)) is None
    assert (
        c.service(db_session).verify(pending, factor, code, "fixture", None, None)[0].id
        == c.user_id
    )


def test_wrong_session_expired_and_cancelled_enrollment(
    setup_case: Case, db_session: Session
) -> None:
    c = setup_case
    service = c.service(db_session)
    _, other_token, _ = service.auth.authenticate(
        email=c.email, password=PASSWORD, client_ip="other"
    )
    other, _ = service.auth.get_active_session(other_token)
    with pytest.raises(AuthError):
        service.confirm(other, c.user_id, c.enrollment_id, c.otp(), "ip")
    db_session.rollback()
    enrollment = db_session.get(MfaEnrollment, c.enrollment_id)
    assert enrollment is not None
    enrollment.expires_at = CLOCK - timedelta(seconds=1)
    db_session.commit()
    with pytest.raises(AuthError):
        service.confirm(c.current(db_session), c.user_id, c.enrollment_id, c.otp(), "ip")
    db_session.rollback()
    service.cancel_enrollment(c.current(db_session), c.user_id, c.enrollment_id)
    assert db_session.get(MfaEnrollment, c.enrollment_id) is None
    assert service.status(c.user_id) == (None, 0)


def test_expired_challenge_cancel_and_bad_ciphertext(
    active_case: Case, db_session: Session
) -> None:
    c = active_case
    service = c.service(db_session)
    first = c.challenge(db_session)
    challenge = db_session.scalar(select(MfaChallenge))
    assert challenge is not None
    challenge.expires_at = CLOCK
    db_session.commit()
    with pytest.raises(AuthError):
        service.verify(first, "totp", c.otp(), "ip", None, None)
    db_session.rollback()
    second = c.challenge(db_session)
    service.cancel_challenge(second)
    with pytest.raises(AuthError):
        service.verify(second, "totp", c.otp(), "ip", None, None)
    db_session.rollback()
    third = c.challenge(db_session)
    credential = db_session.scalar(select(MfaCredential))
    assert credential is not None
    credential.ciphertext = b"invalid"
    db_session.commit()
    with pytest.raises(AuthError) as error:
        service.verify(third, "totp", c.otp(), "ip", None, None)
    assert error.value.status_code == 503


def test_real_redis_scopes_and_production_fail_closed(
    active_case: Case, db_session: Session
) -> None:
    c = active_case
    raw = c.challenge(db_session)
    key = str(uuid4())
    with Redis.from_url(get_settings().redis_url) as redis:
        assert redis.ping()
        limiter = RedisLoginRateLimiter(redis, fail_closed=True)
        limiter.check_rate_limit(scope="mfa:test", key_value=key, max_attempts=1, window_seconds=15)
        with pytest.raises(AuthError) as error:
            limiter.check_rate_limit(
                scope="mfa:test", key_value=key, max_attempts=1, window_seconds=15
            )
        assert error.value.status_code == 429
    with Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.1) as unreachable:
        service = MfaService(
            AuthService(
                db_session,
                settings=c.settings,
                rate_limiter=RedisLoginRateLimiter(unreachable, fail_closed=True),
            )
        )
        with pytest.raises(AuthError) as error:
            service.verify(raw, "totp", c.otp(), "ip", None, None)
        assert error.value.status_code == 503
    assert db_session.scalar(select(func.count(AuthSession.id))) == 1


@pytest.mark.parametrize("operation", ["start", "activate", "disable", "regenerate"])
def test_security_mutation_rollback_restores_previous_state(
    operation: str,
    setup_case: Case,
    db_session: Session,
) -> None:
    c = setup_case
    if operation in {"disable", "regenerate"}:
        c.activate(db_session)
    service = c.service(db_session)
    before = service.status(c.user_id)
    codes = db_session.scalars(
        select(MfaRecoveryCode.code_hash).order_by(MfaRecoveryCode.code_hash)
    ).all()
    notices = db_session.scalar(select(func.count(EmailOutbox.id)))

    def fail(db: Session) -> None:
        db.flush()
        raise RuntimeError("injected failure prior to commit")

    event.listen(db_session, "before_commit", fail, once=True)
    with pytest.raises(RuntimeError, match="injected failure"):
        if operation == "start":
            service.start(c.current(db_session), c.user_id, PASSWORD, "ip")
        elif operation == "activate":
            c.activate(db_session)
        else:
            service.manage(
                c.current(db_session),
                c.user_id,
                PASSWORD,
                "recovery_code",
                c.codes[0],
                operation == "disable",
                "ip",
            )
    db_session.rollback()
    assert service.status(c.user_id) == before
    assert service.auth.get_active_session(c.token)[0].id == c.session_id
    assert (
        db_session.scalars(
            select(MfaRecoveryCode.code_hash).order_by(MfaRecoveryCode.code_hash)
        ).all()
        == codes
    )
    assert db_session.scalar(select(func.count(EmailOutbox.id))) == notices
    if operation in {"start", "activate"}:
        assert db_session.get(MfaEnrollment, c.enrollment_id) is not None


def test_mfa_outbox_survives_dispatch_failure_and_delivers_without_secrets(
    setup_case: Case,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.auth.email_provider import FakeEmailProvider
    from app.auth.outbox import EmailOutboxService
    from app.workers.email_tasks import dispatch_outbox_email

    def unavailable(_id: str) -> None:
        raise ConnectionError("test broker unavailable")

    monkeypatch.setattr("app.workers.email_tasks.deliver_outbox_email.delay", unavailable)
    monkeypatch.setattr("app.auth.mfa.dispatch_outbox_email", dispatch_outbox_email)
    setup_case.activate(db_session)
    row = db_session.scalar(select(EmailOutbox).where(EmailOutbox.template_name == "mfa_enabled"))
    assert row is not None and row.status == "pending" and row.encrypted_payload
    provider = FakeEmailProvider()
    assert EmailOutboxService.process_message(
        db_session, outbox_id=row.id, provider=provider, settings=setup_case.settings
    )
    message = provider.sent_messages[0]
    assert setup_case.secret not in message.text_body
    assert all(code not in message.text_body for code in setup_case.codes)


def test_reactivation_rejects_challenges_and_sessions_from_before_suspension(
    active_case: Case,
    db_session: Session,
) -> None:
    c = active_case
    pending = c.challenge(db_session)
    user = db_session.get(User, c.user_id)
    assert user is not None
    user.set_status(AccountStatus.SUSPENDED)
    db_session.commit()
    user.set_status(AccountStatus.ACTIVE)
    db_session.commit()
    with pytest.raises(AuthError):
        c.service(db_session).verify(pending, "totp", c.otp(), "ip", None, None)
    with pytest.raises(AuthError):
        c.service(db_session).auth.get_active_session(c.token)
    assert c.service(db_session).status(c.user_id)[1] == 10


def run_pair(engine: Engine, owner: UUID, first, second, *, lock_first=None):
    """First worker owns the relevant row before either contender starts its operation."""
    barrier = Barrier(2, timeout=10)

    def worker(index: int, operation):
        with Session(engine, expire_on_commit=False) as db:
            db.execute(text("SET LOCAL lock_timeout = '8s'"))
            if index == 0:
                target = (
                    lock_first
                    if lock_first is not None
                    else select(User.id).where(User.id == owner)
                )
                db.execute(target.with_for_update())
            barrier.wait()
            try:
                return operation(db)
            except AuthError as exc:
                db.rollback()
                return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        winner = pool.submit(worker, 0, first)
        contender = pool.submit(worker, 1, second)
        return winner.result(timeout=20), contender.result(timeout=20)


@pytest.mark.parametrize("scenario", ["same_totp", "same_recovery", "same_challenge"])
def test_mfa_matrix_single_consumer(
    scenario, active_case: Case, db_session: Session, test_engine: Engine
):
    c = active_case
    first = c.challenge(db_session)
    second = first if scenario == "same_challenge" else c.challenge(db_session)
    method = "recovery_code" if scenario == "same_recovery" else "totp"
    code = c.codes[0] if method == "recovery_code" else c.otp()
    a, b = run_pair(
        test_engine,
        c.user_id,
        lambda db: c.service(db).verify(first, method, code, "first", None, None),
        lambda db: c.service(db).verify(second, method, code, "second", None, None),
    )
    assert isinstance(a, tuple) and isinstance(b, AuthError)
    assert c.service(db_session).auth.get_active_session(a[1])[1].id == c.user_id
    assert db_session.scalar(select(func.count(AuthSession.id))) == 2


@pytest.mark.parametrize("other", ["confirm", "cancel", "revoke", "login"])
@pytest.mark.parametrize("other_first", [True, False])
def test_mfa_matrix_enrollment(
    other, other_first, setup_case: Case, db_session: Session, test_engine: Engine
):
    c = setup_case

    def confirm(db):
        return c.service(db).confirm(c.current(db), c.user_id, c.enrollment_id, c.otp(), "confirm")

    def compete(db):
        service = c.service(db)
        if other == "confirm":
            return confirm(db)
        if other == "cancel":
            return service.cancel_enrollment(c.current(db), c.user_id, c.enrollment_id)
        if other == "revoke":
            return service.auth.revoke_owned_session(user_id=c.user_id, session_id=c.session_id)
        try:
            return service.auth.authenticate(email=c.email, password=PASSWORD, client_ip="other")
        except MfaRequired:
            return "challenge"

    if other_first:
        other_result, confirmation = run_pair(test_engine, c.user_id, compete, confirm)
    else:
        session_lock = select(AuthSession.id).where(AuthSession.id == c.session_id)
        confirmation, other_result = run_pair(
            test_engine,
            c.user_id,
            confirm,
            compete,
            lock_first=session_lock if other == "revoke" else None,
        )
    enabled, remaining = c.service(db_session).status(c.user_id)
    if other_first and other in {"cancel", "revoke"}:
        assert isinstance(confirmation, AuthError) and enabled is None and remaining == 0
    else:
        assert enabled is not None and remaining == 10
        if other == "confirm":
            assert isinstance(confirmation if other_first else other_result, AuthError)
        if other == "login":
            if other_first:
                assert isinstance(other_result, tuple)
                with pytest.raises(AuthError):
                    c.service(db_session).auth.get_active_session(other_result[1])
            else:
                assert other_result == "challenge"
    if other == "revoke":
        assert db_session.scalar(
            select(AuthSession.revoked_at).where(AuthSession.id == c.session_id)
        )


@pytest.mark.parametrize(
    "change", ["reset", "password", "suspended", "disabled", "mfa_disable", "regenerate", "cancel"]
)
@pytest.mark.parametrize("change_first", [True, False])
def test_mfa_matrix_challenge_vs_state_change(
    change, change_first, active_case: Case, db_session: Session, test_engine: Engine
):
    c = active_case
    pending = c.challenge(db_session)
    reset = c.reset_token(db_session) if change == "reset" else None

    def verify(db):
        return c.service(db).verify(pending, "recovery_code", c.codes[0], "verify", None, None)

    def compete(db):
        service = c.service(db)
        if change == "reset":
            service.auth.reset_password(
                raw_token=reset, new_password=NEW_PASSWORD, client_ip="fixture"
            )
        elif change == "password":
            service.auth.change_password(
                user_id=c.user_id,
                current_session=c.current(db),
                current_password=PASSWORD,
                new_password=NEW_PASSWORD,
                ip_prefix=None,
                user_agent_summary=None,
            )
        elif change in {"suspended", "disabled"}:
            user = db.get(User, c.user_id)
            user.set_status(AccountStatus(change))
            db.commit()
        elif change == "cancel":
            service.cancel_challenge(pending)
        else:
            service.manage(
                c.current(db),
                c.user_id,
                PASSWORD,
                "totp",
                c.otp(),
                change == "mfa_disable",
                "fixture",
            )

    if change_first:
        other, result = run_pair(test_engine, c.user_id, compete, verify)
        assert isinstance(result, AuthError)
    else:
        result, other = run_pair(test_engine, c.user_id, verify, compete)
        assert isinstance(result, tuple)
        if change != "cancel":
            with pytest.raises(AuthError):
                c.service(db_session).auth.get_active_session(result[1])
    assert other is None
    if change == "mfa_disable":
        assert c.service(db_session).status(c.user_id) == (None, 0)
    if change == "regenerate":
        assert c.service(db_session).status(c.user_id)[1] == 10


def test_mfa_matrix_two_regenerations(active_case: Case, db_session: Session, test_engine: Engine):
    c = active_case

    def regenerate(db):
        return c.service(db).manage(
            c.current(db), c.user_id, PASSWORD, "totp", c.otp(), False, "ip"
        )

    a, b = run_pair(test_engine, c.user_id, regenerate, regenerate)
    assert isinstance(a, tuple) and isinstance(b, AuthError)
    assert db_session.scalar(select(func.count(func.distinct(MfaRecoveryCode.generation_id)))) == 1
    assert c.service(db_session).status(c.user_id)[1] == 10


def test_mfa_matrix_simultaneous_failures_stop_at_durable_limit(
    active_case: Case, db_session: Session, test_engine: Engine
):
    c = active_case
    raw = c.challenge(db_session)

    def fail(db):
        return c.service(db).verify(raw, "recovery_code", "invalid", "ip", None, None)

    statuses = []
    for _ in range(3):
        statuses.extend(error.status_code for error in run_pair(test_engine, c.user_id, fail, fail))
    assert statuses.count(400) == 5 and statuses.count(429) == 1
    assert db_session.scalar(select(MfaChallenge.failed_attempts)) == 5


@pytest.mark.parametrize("kind", ["challenge", "enrollment"])
@pytest.mark.parametrize("cleanup_first", [False, True])
def test_mfa_matrix_retention_respects_locked_eligible_transient(
    kind, cleanup_first: bool, setup_case: Case, db_session: Session, test_engine: Engine
):
    c = setup_case
    if kind == "challenge":
        c.activate(db_session)
        raw = c.challenge(db_session)
        transient = db_session.scalar(select(MfaChallenge))
        assert transient is not None
        expiry = transient.expires_at

        def consume(db):
            return c.service(db).verify(raw, "totp", c.otp(), "verify", None, None)

        model = MfaChallenge
    else:
        transient = db_session.get(MfaEnrollment, c.enrollment_id)
        assert transient is not None
        expiry = transient.expires_at

        def consume(db):
            return c.service(db).confirm(
                c.current(db), c.user_id, c.enrollment_id, c.otp(), "confirm"
            )

        model = MfaEnrollment

    def cleanup(db):
        return purge_expired_mfa_data(db, now=expiry)[model.__tablename__]

    assert purge_expired_mfa_data(db_session, now=CLOCK)[model.__tablename__] == 0
    db_session.rollback()
    row_lock = select(model.id).where(model.id == transient.id)
    if cleanup_first:
        count, result = run_pair(test_engine, c.user_id, cleanup, consume, lock_first=row_lock)
        assert count == 1 and isinstance(result, AuthError)
        return

    result, count = run_pair(
        test_engine,
        c.user_id,
        consume,
        cleanup,
        lock_first=row_lock,
    )
    assert isinstance(result, tuple) and count in {0, 1}
    db_session.expire_all()
    if kind == "enrollment":
        assert c.service(db_session).status(c.user_id)[1] == 10
    else:
        assert c.service(db_session).auth.get_active_session(result[1])[1].id == c.user_id
