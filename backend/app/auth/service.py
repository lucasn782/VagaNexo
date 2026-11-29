"""Authentication, account lifecycle, session management, and profile ownership claims."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.auth.exceptions import (
    AuthenticationRequiredError,
    InvalidActionTokenError,
    InvalidCredentialsError,
    InvalidUserDataError,
    MfaRequired,
    RegistrationDisabledError,
    UserAlreadyExistsError,
)
from app.auth.mfa import credential_for, invalidate_mfa_transients, issue_challenge
from app.auth.outbox import EmailOutboxService
from app.auth.rate_limit import RateLimiter, RedisLoginRateLimiter
from app.auth.security import (
    dummy_verify_password,
    generate_csrf_token,
    generate_session_token,
    hash_password,
    hash_token,
    needs_rehash,
    normalize_email,
    verify_password,
)
from app.auth.tokens import ActionTokenService
from app.core.config import Settings, get_settings
from app.models.account_action_token import AccountActionToken
from app.models.auth_session import AuthSession
from app.models.candidate_profile import CandidateProfile
from app.models.enums import AccountStatus, ActionTokenPurpose
from app.models.user import User
from app.profile.exceptions import ConflictError, ProfileNotFoundError
from app.workers.email_tasks import dispatch_outbox_email

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class AuthService:
    """Server-side user identity, lifecycle, and opaque session management."""

    def __init__(
        self,
        session: Session,
        *,
        settings: Settings | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.rate_limiter = rate_limiter or RedisLoginRateLimiter.from_settings(self.settings)

    def create_user(
        self,
        *,
        email: str,
        password: str,
        is_active: bool = True,
        verify_email: bool = False,
    ) -> User:
        normalized = normalize_email(email)
        password_hash = hash_password(password)
        account_status = AccountStatus.ACTIVE if is_active else AccountStatus.DISABLED
        now = _utcnow()
        user = User(
            email=normalized,
            password_hash=password_hash,
            status=account_status.value,
            is_active=is_active,
            email_verified_at=_utcnow() if verify_email else None,
            password_changed_at=now,
        )
        self.session.add(user)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise UserAlreadyExistsError() from exc
        self.session.refresh(user)
        logger.info("Provisioned user account %s", user.id)
        return user

    def register_public_user(
        self,
        *,
        email: str,
        client_ip: str,
    ) -> uuid.UUID | None:
        if not self.settings.auth_public_registration_enabled:
            raise RegistrationDisabledError()

        self.rate_limiter.check_rate_limit(
            scope="general_auth",
            key_value=client_ip or "unknown",
            max_attempts=self.settings.auth_general_rate_limit_max_attempts,
            window_seconds=self.settings.auth_general_rate_limit_window_seconds,
        )
        self.rate_limiter.check_rate_limit(
            scope="register",
            key_value=client_ip or "unknown",
            max_attempts=self.settings.auth_register_rate_limit_max_attempts,
            window_seconds=self.settings.auth_register_rate_limit_window_seconds,
        )

        normalized = normalize_email(email)
        existing = self.session.scalar(
            select(User)
            .where(User.email == normalized)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if existing is not None:
            # Anti-enumeration: never disclose account existence or status.
            # Resending here would let repeated public registrations revoke the
            # owner's current verification token. Use the separately throttled
            # resend endpoint for pending accounts instead.
            return None

        user = User(
            email=normalized,
            password_hash=None,
            status=AccountStatus.PENDING_VERIFICATION.value,
            is_active=False,
            email_verified_at=None,
            password_changed_at=_utcnow(),
        )
        self.session.add(user)
        try:
            self.session.flush()
            outbox_id = self._issue_verification_and_outbox(user)
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            # Concurrent registration race: return uniform response without leaking DB state.
            return None

        dispatch_outbox_email(outbox_id)
        logger.info("Registered pending user account %s", user.id)
        return outbox_id

    def verify_email(self, *, raw_token: str, new_password: str, client_ip: str) -> User:
        self.rate_limiter.check_rate_limit(
            scope="general_auth",
            key_value=client_ip or "unknown",
            max_attempts=self.settings.auth_general_rate_limit_max_attempts,
            window_seconds=self.settings.auth_general_rate_limit_window_seconds,
        )

        # Hash before acquiring the account lock so Argon2id does not extend the
        # critical section. The password is first supplied after email ownership
        # has been proven by the single-use verification token.
        password_hash = hash_password(new_password)
        _, user_id = ActionTokenService.consume_token(
            self.session,
            raw_token=raw_token,
            purpose=ActionTokenPurpose.EMAIL_VERIFICATION,
        )
        user = self.session.scalar(
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None or user.status != AccountStatus.PENDING_VERIFICATION.value:
            self.session.rollback()
            raise InvalidActionTokenError()

        now = _utcnow()
        user.password_hash = password_hash
        user.password_changed_at = now
        user.set_status(AccountStatus.ACTIVE)
        if user.email_verified_at is None:
            user.email_verified_at = now
        self.session.commit()
        self.session.refresh(user)
        logger.info("Verified email for user account %s", user.id)
        return user

    def resend_verification(self, *, email: str, client_ip: str) -> uuid.UUID | None:
        self.rate_limiter.check_rate_limit(
            scope="general_auth",
            key_value=client_ip or "unknown",
            max_attempts=self.settings.auth_general_rate_limit_max_attempts,
            window_seconds=self.settings.auth_general_rate_limit_window_seconds,
        )
        self.rate_limiter.check_rate_limit(
            scope="email_resend:ip",
            key_value=client_ip or "unknown",
            max_attempts=self.settings.auth_resend_rate_limit_max_attempts,
            window_seconds=self.settings.auth_resend_rate_limit_window_seconds,
        )

        try:
            normalized = normalize_email(email)
        except InvalidUserDataError:
            return None

        self.rate_limiter.check_rate_limit(
            scope="email_resend:acct",
            key_value=normalized,
            max_attempts=self.settings.auth_resend_rate_limit_max_attempts,
            window_seconds=self.settings.auth_resend_rate_limit_window_seconds,
        )

        user = self.session.scalar(
            select(User)
            .where(User.email == normalized)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None or user.status != AccountStatus.PENDING_VERIFICATION.value:
            # Anti-enumeration: uniform response, no unnecessary emails for verified/active users.
            return None

        outbox_id = self._issue_verification_and_outbox(user)
        self.session.commit()
        dispatch_outbox_email(outbox_id)
        return outbox_id

    def _issue_verification_and_outbox(self, user: User) -> uuid.UUID:
        ttl = timedelta(hours=self.settings.email_verification_ttl_hours)
        _, raw_token = ActionTokenService.issue_token(
            self.session,
            user_id=user.id,
            purpose=ActionTokenPurpose.EMAIL_VERIFICATION,
            ttl=ttl,
        )
        outbox = EmailOutboxService.enqueue_verification_email(
            self.session,
            user_id=user.id,
            recipient_email=user.email,
            raw_token=raw_token,
            settings=self.settings,
        )
        return outbox.id

    def authenticate(
        self,
        *,
        email: str,
        password: str,
        client_ip: str,
        ip_prefix: str | None = None,
        user_agent_summary: str | None = None,
    ) -> tuple[User, str, str]:
        self.rate_limiter.check_rate_limit(
            scope="general_auth",
            key_value=client_ip or "unknown",
            max_attempts=self.settings.auth_general_rate_limit_max_attempts,
            window_seconds=self.settings.auth_general_rate_limit_window_seconds,
        )
        try:
            normalized = normalize_email(email)
        except InvalidUserDataError:
            self.rate_limiter.check_login_allowed(
                client_ip=client_ip,
                normalized_email="__invalid__",
            )
            self.rate_limiter.record_login_failure(
                client_ip=client_ip,
                normalized_email="__invalid__",
            )
            dummy_verify_password(password)
            raise InvalidCredentialsError() from None

        self.rate_limiter.check_login_allowed(
            client_ip=client_ip,
            normalized_email=normalized,
        )

        user = self.session.scalar(
            select(User)
            .where(User.email == normalized)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None:
            self.rate_limiter.record_login_failure(
                client_ip=client_ip,
                normalized_email=normalized,
            )
            dummy_verify_password(password)
            raise InvalidCredentialsError()

        # Recheck account-scoped failures after taking the per-user row lock.
        # Concurrent requests can all pass the pre-query check before any of
        # them records a failure; this serialized recheck prevents that batch
        # from bypassing the account limit.
        self.rate_limiter.check_login_allowed(
            client_ip=client_ip,
            normalized_email=normalized,
        )

        current_password_hash = user.password_hash
        password_matches = (
            verify_password(current_password_hash, password) if current_password_hash else False
        )
        if current_password_hash is None:
            dummy_verify_password(password)
        if not password_matches:
            self.rate_limiter.record_login_failure(
                client_ip=client_ip,
                normalized_email=normalized,
            )
            raise InvalidCredentialsError()
        assert current_password_hash is not None

        if (
            user.status != AccountStatus.ACTIVE.value
            or not user.is_active
            or user.password_reset_required
        ):
            self.rate_limiter.record_login_failure(
                client_ip=client_ip,
                normalized_email=normalized,
            )
            raise InvalidCredentialsError()

        self.rate_limiter.record_login_success(
            client_ip=client_ip,
            normalized_email=normalized,
        )

        if needs_rehash(current_password_hash):
            user.password_hash = hash_password(password)

        credential = credential_for(self.session, user.id)
        if credential is not None:
            challenge = issue_challenge(self.session, credential)
            self.session.commit()
            raise MfaRequired(challenge)

        raw_session_token, raw_csrf_token = self._create_session(
            user, ip_prefix, user_agent_summary
        )
        self.session.commit()
        return user, raw_session_token, raw_csrf_token

    def _create_session(
        self, user: User, ip_prefix: str | None, user_agent_summary: str | None
    ) -> tuple[str, str]:
        raw_session_token = generate_session_token()
        raw_csrf_token = generate_csrf_token()
        now = _utcnow()
        auth_session = AuthSession(
            user_id=user.id,
            token_hash=hash_token(raw_session_token),
            csrf_token_hash=hash_token(raw_csrf_token),
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(seconds=self.settings.auth_session_ttl_seconds),
            ip_prefix=ip_prefix,
            user_agent_summary=user_agent_summary,
        )
        self.session.add(auth_session)
        return raw_session_token, raw_csrf_token

    def get_active_session(self, raw_session_token: str | None) -> tuple[AuthSession, User]:
        if not raw_session_token:
            raise AuthenticationRequiredError()

        token_digest = hash_token(raw_session_token)
        auth_session = self.session.scalar(
            select(AuthSession)
            .where(AuthSession.token_hash == token_digest)
            .execution_options(populate_existing=True)
        )
        if auth_session is None:
            raise AuthenticationRequiredError()

        now = _utcnow()
        expires_at = auth_session.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)

        if auth_session.revoked_at is not None or expires_at <= now:
            raise AuthenticationRequiredError("session expired or revoked")

        user = self.session.scalar(
            select(User)
            .where(User.id == auth_session.user_id)
            .execution_options(populate_existing=True)
        )
        if (
            user is None
            or user.status != AccountStatus.ACTIVE.value
            or not user.is_active
            or user.password_reset_required
        ):
            raise AuthenticationRequiredError("user account is inactive")

        last_seen_at = auth_session.last_seen_at
        if last_seen_at.tzinfo is None:
            last_seen_at = last_seen_at.replace(tzinfo=UTC)
        interval = timedelta(seconds=self.settings.auth_session_last_seen_update_seconds)
        if last_seen_at <= now - interval:
            updated = self.session.execute(
                update(AuthSession)
                .where(
                    AuthSession.id == auth_session.id,
                    AuthSession.revoked_at.is_(None),
                    AuthSession.expires_at > now,
                    AuthSession.last_seen_at <= now - interval,
                )
                .values(last_seen_at=now)
                .execution_options(synchronize_session=False)
            )
            if int(getattr(updated, "rowcount", 0) or 0):
                set_committed_value(auth_session, "last_seen_at", now)
                self.session.commit()
        return auth_session, user

    def issue_csrf_token(self, auth_session: AuthSession) -> str:
        raw_csrf_token = generate_csrf_token()
        auth_session.csrf_token_hash = hash_token(raw_csrf_token)
        now = _utcnow()
        last_seen_at = auth_session.last_seen_at
        if last_seen_at.tzinfo is None:
            last_seen_at = last_seen_at.replace(tzinfo=UTC)
        interval = timedelta(seconds=self.settings.auth_session_last_seen_update_seconds)
        if last_seen_at <= now - interval:
            auth_session.last_seen_at = now
        self.session.commit()
        return raw_csrf_token

    def revoke_session(self, auth_session: AuthSession) -> None:
        if auth_session.revoked_at is None:
            auth_session.revoked_at = _utcnow()
            self.session.commit()

    def request_password_reset(self, *, email: str, client_ip: str) -> None:
        self.rate_limiter.check_rate_limit(
            scope="general_auth",
            key_value=client_ip or "unknown",
            max_attempts=self.settings.auth_general_rate_limit_max_attempts,
            window_seconds=self.settings.auth_general_rate_limit_window_seconds,
        )
        try:
            normalized = normalize_email(email)
        except InvalidUserDataError:
            normalized = "__invalid__"
        self.rate_limiter.check_rate_limit(
            scope="password_reset:ip",
            key_value=client_ip or "unknown",
            max_attempts=self.settings.auth_password_reset_rate_limit_max_attempts,
            window_seconds=self.settings.auth_sensitive_rate_limit_window_seconds,
        )
        self.rate_limiter.check_rate_limit(
            scope="password_reset:acct",
            key_value=normalized,
            max_attempts=self.settings.auth_password_reset_rate_limit_max_attempts,
            window_seconds=self.settings.auth_sensitive_rate_limit_window_seconds,
        )
        # Same Argon2id work for eligible and ineligible addresses reduces timing signals.
        dummy_verify_password("password-reset-request")
        if normalized == "__invalid__":
            return
        user = self.session.scalar(
            select(User)
            .where(User.email == normalized)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None or user.status != AccountStatus.ACTIVE.value or not user.is_active:
            return

        _, raw_token = ActionTokenService.issue_token(
            self.session,
            user_id=user.id,
            purpose=ActionTokenPurpose.PASSWORD_RESET,
            ttl=timedelta(minutes=self.settings.auth_password_reset_ttl_minutes),
        )
        outbox = EmailOutboxService.enqueue_password_reset_email(
            self.session,
            user_id=user.id,
            recipient_email=user.email,
            raw_token=raw_token,
            settings=self.settings,
        )
        outbox_id = outbox.id
        self.session.commit()
        dispatch_outbox_email(outbox_id)

    def reset_password(self, *, raw_token: str, new_password: str, client_ip: str) -> None:
        self.rate_limiter.check_rate_limit(
            scope="general_auth",
            key_value=client_ip or "unknown",
            max_attempts=self.settings.auth_general_rate_limit_max_attempts,
            window_seconds=self.settings.auth_general_rate_limit_window_seconds,
        )
        digest = hash_token(raw_token or "invalid")
        self.rate_limiter.check_rate_limit(
            scope="password_reset_token:ip",
            key_value=f"{client_ip or 'unknown'}:{digest}",
            max_attempts=self.settings.auth_password_reset_rate_limit_max_attempts,
            window_seconds=self.settings.auth_sensitive_rate_limit_window_seconds,
        )
        new_password_hash = hash_password(new_password)
        _, user_id = ActionTokenService.consume_token(
            self.session,
            raw_token=raw_token,
            purpose=ActionTokenPurpose.PASSWORD_RESET,
        )
        user = self.session.scalar(
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None or user.status != AccountStatus.ACTIVE.value or not user.is_active:
            self.session.rollback()
            raise InvalidActionTokenError()

        now = _utcnow()
        user.password_hash = new_password_hash
        user.password_changed_at = now
        user.password_reset_required = False
        self.session.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        self._revoke_unused_password_reset_tokens(user.id, now)
        invalidate_mfa_transients(self.session, user.id)
        outbox_id = self._enqueue_password_changed_notification(user)
        self.session.commit()
        dispatch_outbox_email(outbox_id)
        logger.info("Password reset completed for user account %s", user.id)

    def change_password(
        self,
        *,
        user_id: uuid.UUID,
        current_session: AuthSession,
        current_password: str,
        new_password: str,
        ip_prefix: str | None,
        user_agent_summary: str | None,
    ) -> tuple[str, str]:
        self.rate_limiter.check_rate_limit(
            scope="general_auth",
            key_value=str(user_id),
            max_attempts=self.settings.auth_sensitive_rate_limit_max_attempts,
            window_seconds=self.settings.auth_sensitive_rate_limit_window_seconds,
        )
        new_password_hash = hash_password(new_password)
        user = self.session.scalar(
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None:
            self.session.rollback()
            raise AuthenticationRequiredError("user account is inactive")
        if (
            user.status != AccountStatus.ACTIVE.value
            or not user.is_active
            or user.password_reset_required
        ):
            self.session.rollback()
            raise AuthenticationRequiredError("user account is inactive")
        if not user.password_hash or not verify_password(user.password_hash, current_password):
            raise InvalidCredentialsError()
        if verify_password(user.password_hash, new_password):
            raise InvalidUserDataError("new password must differ from the current password")

        now = _utcnow()
        original_token_hash = current_session.token_hash
        locked_session = self.session.scalar(
            select(AuthSession)
            .where(
                AuthSession.id == current_session.id,
                AuthSession.user_id == user.id,
                AuthSession.token_hash == original_token_hash,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        # `now` was captured before the SELECT FOR UPDATE. The query may wait
        # behind another transaction long enough for this session to expire.
        # Recheck against the clock only after the row lock has been acquired.
        now = _utcnow()
        if locked_session is None or locked_session.expires_at <= now:
            self.session.rollback()
            raise AuthenticationRequiredError("session expired or revoked")
        current_session = locked_session
        user.password_hash = new_password_hash
        user.password_changed_at = now
        user.password_reset_required = False
        self.session.execute(
            update(AuthSession)
            .where(
                AuthSession.user_id == user.id,
                AuthSession.id != current_session.id,
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        raw_session_token = generate_session_token()
        raw_csrf_token = generate_csrf_token()
        current_session.token_hash = hash_token(raw_session_token)
        current_session.csrf_token_hash = hash_token(raw_csrf_token)
        current_session.last_seen_at = now
        current_session.expires_at = now + timedelta(seconds=self.settings.auth_session_ttl_seconds)
        current_session.ip_prefix = ip_prefix
        current_session.user_agent_summary = user_agent_summary
        self._revoke_unused_password_reset_tokens(user.id, now)
        invalidate_mfa_transients(self.session, user.id)
        outbox_id = self._enqueue_password_changed_notification(user)
        self.session.commit()
        dispatch_outbox_email(outbox_id)
        logger.info("Password changed for user account %s", user.id)
        return raw_session_token, raw_csrf_token

    def list_active_sessions(self, *, user_id: uuid.UUID) -> list[AuthSession]:
        now = _utcnow()
        return list(
            self.session.scalars(
                select(AuthSession)
                .where(
                    AuthSession.user_id == user_id,
                    AuthSession.revoked_at.is_(None),
                    AuthSession.expires_at > now,
                )
                .order_by(AuthSession.last_seen_at.desc(), AuthSession.created_at.desc())
            ).all()
        )

    def revoke_owned_session(self, *, user_id: uuid.UUID, session_id: uuid.UUID) -> bool:
        result = self.session.execute(
            update(AuthSession)
            .where(
                AuthSession.id == session_id,
                AuthSession.user_id == user_id,
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=_utcnow())
        )
        self.session.commit()
        return bool(int(getattr(result, "rowcount", 0) or 0))

    def revoke_other_sessions(self, *, user_id: uuid.UUID, current_session_id: uuid.UUID) -> int:
        result = self.session.execute(
            update(AuthSession)
            .where(
                AuthSession.user_id == user_id,
                AuthSession.id != current_session_id,
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=_utcnow())
        )
        self.session.commit()
        return int(getattr(result, "rowcount", 0) or 0)

    def _revoke_unused_password_reset_tokens(self, user_id: uuid.UUID, now: datetime) -> None:
        self.session.execute(
            update(AccountActionToken)
            .where(
                AccountActionToken.user_id == user_id,
                AccountActionToken.purpose == ActionTokenPurpose.PASSWORD_RESET.value,
                AccountActionToken.consumed_at.is_(None),
                AccountActionToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )

    def _enqueue_password_changed_notification(self, user: User) -> uuid.UUID:
        outbox = EmailOutboxService.enqueue_password_changed_email(
            self.session,
            user_id=user.id,
            recipient_email=user.email,
            settings=self.settings,
        )
        return outbox.id

    def claim_profile(self, *, profile_id: uuid.UUID, email: str) -> CandidateProfile:
        normalized = normalize_email(email)
        user = self.session.scalar(select(User).where(User.email == normalized))
        if user is None:
            raise InvalidUserDataError("target user account does not exist")

        result = self.session.execute(
            update(CandidateProfile)
            .where(
                CandidateProfile.id == profile_id,
                CandidateProfile.user_id.is_(None),
            )
            .values(user_id=user.id)
            .returning(CandidateProfile.id)
        )
        updated_id = result.scalar_one_or_none()
        if updated_id is None:
            self.session.rollback()
            exists = self.session.scalar(
                select(CandidateProfile.id).where(CandidateProfile.id == profile_id)
            )
            if exists is None:
                raise ProfileNotFoundError("profile not found")
            raise ConflictError("profile already has an assigned owner")

        self.session.commit()
        profile = self.session.scalar(
            select(CandidateProfile).where(CandidateProfile.id == profile_id)
        )
        assert profile is not None
        logger.info("Assigned legacy profile %s to user %s", profile.id, user.id)
        return profile
