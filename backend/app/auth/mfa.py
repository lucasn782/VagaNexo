from __future__ import annotations

import base64
import logging
import secrets
from datetime import UTC, datetime, timedelta
from io import BytesIO
from typing import TYPE_CHECKING, Literal
from uuid import UUID, uuid4

import pyotp
import qrcode
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.auth.exceptions import (
    AuthenticationRequiredError,
    InvalidCredentialsError,
    MfaVerificationError,
    RateLimitExceededError,
)
from app.auth.mfa_crypto import (
    decrypt_secret,
    encrypt_secret,
    generate_recovery_code,
    matching_step,
    recovery_digest,
)
from app.auth.outbox import EmailOutboxService
from app.auth.security import (
    generate_csrf_token,
    generate_session_token,
    hash_token,
    verify_password,
)
from app.models.auth_session import AuthSession
from app.models.enums import AccountStatus
from app.models.mfa import MfaChallenge, MfaCredential, MfaEnrollment, MfaRecoveryCode
from app.models.user import User
from app.workers.email_tasks import dispatch_outbox_email

if TYPE_CHECKING:
    from app.auth.service import AuthService

Factor = Literal["totp", "recovery_code"]
CHALLENGE_TTL = 300
ENROLLMENT_TTL = 600
ATTEMPTS = 5
logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(UTC)


def credential_for(db: Session, user_id: UUID) -> MfaCredential | None:
    return db.scalar(
        select(MfaCredential)
        .where(MfaCredential.user_id == user_id)
        .execution_options(populate_existing=True)
    )


def invalidate_mfa_transients(db: Session, user_id: UUID) -> None:
    db.execute(delete(MfaEnrollment).where(MfaEnrollment.user_id == user_id))
    credentials = select(MfaCredential.id).where(MfaCredential.user_id == user_id)
    db.execute(delete(MfaChallenge).where(MfaChallenge.credential_id.in_(credentials)))


def challenge_digest(raw: str) -> str:
    return hash_token("mfa:challenge:" + raw)


def issue_challenge(db: Session, credential: MfaCredential) -> str:
    raw = secrets.token_urlsafe(32)
    db.add(
        MfaChallenge(
            credential_id=credential.id,
            token_hash=challenge_digest(raw),
            expires_at=utcnow() + timedelta(seconds=CHALLENGE_TTL),
        )
    )
    return raw


class MfaService:
    def __init__(self, auth: AuthService) -> None:
        self.auth = auth
        self.db = auth.session
        self.settings = auth.settings

    def _limit(self, scope: str, key: str | UUID, maximum: int) -> None:
        self.auth.rate_limiter.check_rate_limit(
            scope="mfa:" + scope, key_value=str(key), max_attempts=maximum, window_seconds=900
        )

    def _lock_user(self, user_id: UUID) -> User:
        user = self.db.scalar(
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            user is None
            or user.status != AccountStatus.ACTIVE.value
            or not user.is_active
            or user.password_reset_required
        ):
            raise AuthenticationRequiredError()
        return user

    def _lock_session(self, session: AuthSession, user_id: UUID) -> tuple[User, AuthSession]:
        session_id, token_hash, csrf_hash = session.id, session.token_hash, session.csrf_token_hash
        user = self._lock_user(user_id)
        locked = self.db.scalar(
            select(AuthSession)
            .where(
                AuthSession.id == session_id,
                AuthSession.user_id == user_id,
                AuthSession.token_hash == token_hash,
                AuthSession.csrf_token_hash == csrf_hash,
                AuthSession.revoked_at.is_(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked is None or locked.expires_at <= utcnow():
            raise AuthenticationRequiredError()
        return user, locked

    @staticmethod
    def _password(user: User, password: str) -> None:
        if not user.password_hash or not verify_password(user.password_hash, password):
            raise InvalidCredentialsError()

    def _new_codes(self, credential_id: UUID) -> list[str]:
        self.db.execute(
            delete(MfaRecoveryCode).where(MfaRecoveryCode.credential_id == credential_id)
        )
        generation_id = uuid4()
        codes = [generate_recovery_code() for _ in range(10)]
        for code in codes:
            digest = recovery_digest(code)
            assert digest is not None
            self.db.add(
                MfaRecoveryCode(
                    credential_id=credential_id,
                    generation_id=generation_id,
                    code_hash=digest,
                )
            )
        return codes

    def _accept_factor(self, credential: MfaCredential, method: Factor, code: str) -> bool:
        # Require a usable credential key for both factor methods.
        secret = decrypt_secret(
            self.settings,
            credential.ciphertext,
            credential.key_version,
            credential.user_id,
            credential.id,
            "credential",
        )
        now = utcnow()
        if method == "totp":
            step = matching_step(secret, code, now)
            if step is None or step <= credential.last_used_step:
                return False
            credential.last_used_step = step
            return True
        digest = recovery_digest(code)
        if digest is None:
            return False
        return (
            self.db.scalar(
                update(MfaRecoveryCode)
                .where(
                    MfaRecoveryCode.credential_id == credential.id,
                    MfaRecoveryCode.code_hash == digest,
                    MfaRecoveryCode.consumed_at.is_(None),
                )
                .values(consumed_at=now)
                .returning(MfaRecoveryCode.id)
            )
            is not None
        )

    def _notice(self, user: User, event: str) -> UUID:
        return EmailOutboxService.enqueue_mfa_notice(
            self.db,
            user_id=user.id,
            recipient_email=user.email,
            event=event,
            settings=self.settings,
        ).id

    def _commit(self, user_id: UUID, event: str, outbox_id: UUID) -> None:
        self.db.commit()
        logger.info("MFA event %s for account %s", event, user_id)
        dispatch_outbox_email(outbox_id)

    def _rotate(self, current: AuthSession) -> tuple[str, str]:
        now = utcnow()
        self.db.execute(
            update(AuthSession)
            .where(
                AuthSession.user_id == current.user_id,
                AuthSession.id != current.id,
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        token, csrf = generate_session_token(), generate_csrf_token()
        current.token_hash = hash_token(token)
        current.csrf_token_hash = hash_token(csrf)
        current.last_seen_at = now
        current.expires_at = now + timedelta(seconds=self.settings.auth_session_ttl_seconds)
        return token, csrf

    def start(
        self, session: AuthSession, user_id: UUID, password: str, ip: str
    ) -> tuple[UUID, str, str, str]:
        self._limit("management_ip", ip, 30)
        self._limit("start", user_id, 5)
        user, current = self._lock_session(session, user_id)
        self._password(user, password)
        if credential_for(self.db, user.id) is not None:
            raise MfaVerificationError("MFA is already enabled")
        self.db.execute(delete(MfaEnrollment).where(MfaEnrollment.user_id == user.id))
        secret = pyotp.random_base32()
        enrollment_id = uuid4()
        encrypted, version = encrypt_secret(
            self.settings, secret, user.id, enrollment_id, "enrollment"
        )
        uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="VagaNexo")
        output = BytesIO()
        qrcode.make(uri).save(output, format="PNG")
        self.db.add(
            MfaEnrollment(
                id=enrollment_id,
                user_id=user.id,
                session_id=current.id,
                ciphertext=encrypted,
                key_version=version,
                expires_at=utcnow() + timedelta(seconds=ENROLLMENT_TTL),
            )
        )
        self.db.commit()
        return enrollment_id, secret, uri, base64.b64encode(output.getvalue()).decode("ascii")

    def _enrollment(
        self, enrollment_id: UUID, user_id: UUID, session_id: UUID
    ) -> MfaEnrollment | None:
        return self.db.scalar(
            select(MfaEnrollment)
            .where(
                MfaEnrollment.id == enrollment_id,
                MfaEnrollment.user_id == user_id,
                MfaEnrollment.session_id == session_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def confirm(
        self, session: AuthSession, user_id: UUID, enrollment_id: UUID, code: str, ip: str
    ) -> tuple[str, str, list[str]]:
        self._limit("management_ip", ip, 30)
        self._limit("confirm_account", user_id, 10)
        user, current = self._lock_session(session, user_id)
        enrollment = self._enrollment(enrollment_id, user.id, current.id)
        if (
            enrollment is None
            or enrollment.expires_at <= utcnow()
            or credential_for(self.db, user.id) is not None
        ):
            raise MfaVerificationError()
        self._limit("enrollment", enrollment.id, 5)
        secret = decrypt_secret(
            self.settings,
            enrollment.ciphertext,
            enrollment.key_version,
            user.id,
            enrollment.id,
            "enrollment",
        )
        now = utcnow()
        step = matching_step(secret, code, now)
        if step is None:
            raise MfaVerificationError()
        credential_id = uuid4()
        encrypted, version = encrypt_secret(
            self.settings, secret, user.id, credential_id, "credential"
        )
        self.db.add(
            MfaCredential(
                id=credential_id,
                user_id=user.id,
                ciphertext=encrypted,
                key_version=version,
                enabled_at=now,
                last_used_step=step,
            )
        )
        self.db.flush()
        codes = self._new_codes(credential_id)
        self.db.delete(enrollment)
        token, csrf = self._rotate(current)
        event = "mfa_enabled"
        self._commit(user.id, event, self._notice(user, event))
        return token, csrf, codes

    def cancel_enrollment(self, session: AuthSession, user_id: UUID, enrollment_id: UUID) -> None:
        user, current = self._lock_session(session, user_id)
        enrollment = self._enrollment(enrollment_id, user.id, current.id)
        if enrollment is not None:
            self.db.delete(enrollment)
        self.db.commit()

    def manage(
        self,
        session: AuthSession,
        user_id: UUID,
        password: str,
        method: Factor,
        code: str,
        disable: bool,
        ip: str,
    ) -> tuple[str, str, list[str]]:
        event = "mfa_disabled" if disable else "mfa_recovery_regenerated"
        self._limit("management_ip", ip, 30)
        self._limit(event, user_id, 5)
        user, current = self._lock_session(session, user_id)
        self._password(user, password)
        credential = credential_for(self.db, user.id)
        if credential is None or not self._accept_factor(credential, method, code):
            raise MfaVerificationError()
        invalidate_mfa_transients(self.db, user.id)
        codes = []
        if disable:
            self.db.delete(credential)
        else:
            codes = self._new_codes(credential.id)
        token, csrf = self._rotate(current)
        self._commit(user.id, event, self._notice(user, event))
        return token, csrf, codes

    def status(self, user_id: UUID) -> tuple[datetime | None, int]:
        result = self.db.execute(
            select(MfaCredential.enabled_at, func.count(MfaRecoveryCode.id))
            .outerjoin(
                MfaRecoveryCode,
                (MfaRecoveryCode.credential_id == MfaCredential.id)
                & MfaRecoveryCode.consumed_at.is_(None),
            )
            .where(MfaCredential.user_id == user_id)
            .group_by(MfaCredential.enabled_at)
        ).one_or_none()
        return (result[0], result[1]) if result else (None, 0)

    def _challenge_owner(self, digest: str) -> UUID | None:
        return self.db.scalar(
            select(MfaCredential.user_id)
            .join(MfaChallenge, MfaChallenge.credential_id == MfaCredential.id)
            .where(MfaChallenge.token_hash == digest)
        )

    def verify(
        self,
        raw: str,
        method: Factor,
        code: str,
        ip: str,
        ip_prefix: str | None,
        agent: str | None,
    ) -> tuple[User, str, str]:
        self._limit("challenge_ip", ip, 30)
        digest = challenge_digest(raw)
        user_id = self._challenge_owner(digest)
        if user_id is None:
            raise MfaVerificationError()
        self._limit("challenge_account", user_id, 10)
        user = self._lock_user(user_id)
        credential = credential_for(self.db, user.id)
        if credential is None:
            raise MfaVerificationError()
        challenge = self.db.scalar(
            select(MfaChallenge)
            .where(
                MfaChallenge.credential_id == credential.id,
                MfaChallenge.token_hash == digest,
                MfaChallenge.consumed_at.is_(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        now = utcnow()
        if challenge is None or challenge.expires_at <= now:
            raise MfaVerificationError()
        if challenge.failed_attempts >= ATTEMPTS:
            raise RateLimitExceededError()
        if not self._accept_factor(credential, method, code):
            challenge.failed_attempts += 1
            self.db.commit()
            raise MfaVerificationError()
        challenge.consumed_at = now
        token, csrf = self.auth._create_session(user, ip_prefix, agent)
        if method == "recovery_code":
            event = "mfa_recovery_used"
            self._commit(user.id, event, self._notice(user, event))
        else:
            self.db.commit()
        return user, token, csrf

    def cancel_challenge(self, raw: str) -> None:
        digest = challenge_digest(raw)
        user_id = self._challenge_owner(digest)
        if user_id is None:
            return
        self.db.execute(select(User.id).where(User.id == user_id).with_for_update())
        self.db.execute(
            delete(MfaChallenge).where(
                MfaChallenge.token_hash == digest,
                MfaChallenge.credential_id.in_(
                    select(MfaCredential.id).where(MfaCredential.user_id == user_id)
                ),
            )
        )
        self.db.commit()
