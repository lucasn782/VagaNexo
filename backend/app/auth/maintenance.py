"""Bounded retention cleanup for expired authentication data."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.core.config import Settings, get_settings
from app.models.account_action_token import AccountActionToken
from app.models.auth_session import AuthSession
from app.models.email_outbox import EmailOutbox
from app.models.enums import EmailOutboxStatus
from app.models.mfa import MfaChallenge, MfaEnrollment, MfaRecoveryCode


def _delete_in_chunks[
    ModelType: (
        AuthSession,
        AccountActionToken,
        EmailOutbox,
        MfaChallenge,
        MfaEnrollment,
        MfaRecoveryCode,
    )
](
    session: Session,
    *,
    model: type[ModelType],
    predicate: ColumnElement[bool],
    batch_size: int,
) -> int:
    deleted = 0
    while True:
        ids = list(
            session.scalars(
                select(model.__table__.c.id)
                .where(predicate)
                .order_by(model.__table__.c.id)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            ).all()
        )
        if not ids:
            return deleted
        removed = session.scalars(
            delete(model).where(model.__table__.c.id.in_(ids)).returning(model.__table__.c.id)
        ).all()
        session.commit()
        deleted += len(removed)


def purge_expired_auth_data(
    session: Session,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """Purge retained expired sessions, tokens, and terminal outbox rows in bounded chunks."""
    current = settings or get_settings()
    instant = now or datetime.now(UTC)
    batch_size = max(1, min(current.auth_cleanup_batch_size, 5000))

    session_cutoff = instant - timedelta(days=current.auth_session_retention_days)
    token_cutoff = instant - timedelta(days=current.auth_action_token_retention_days)
    outbox_cutoff = instant - timedelta(days=current.auth_email_outbox_retention_days)

    sessions = _delete_in_chunks(
        session,
        model=AuthSession,
        predicate=or_(
            AuthSession.expires_at < session_cutoff,
            AuthSession.revoked_at < session_cutoff,
        ),
        batch_size=batch_size,
    )
    tokens = _delete_in_chunks(
        session,
        model=AccountActionToken,
        predicate=or_(
            AccountActionToken.expires_at < token_cutoff,
            AccountActionToken.consumed_at < token_cutoff,
            AccountActionToken.revoked_at < token_cutoff,
        ),
        batch_size=batch_size,
    )
    outbox = _delete_in_chunks(
        session,
        model=EmailOutbox,
        predicate=(
            EmailOutbox.status.in_([EmailOutboxStatus.SENT.value, EmailOutboxStatus.FAILED.value])
            & (EmailOutbox.created_at < outbox_cutoff)
        ),
        batch_size=batch_size,
    )
    return {"sessions": sessions, "tokens": tokens, "outbox": outbox}


def purge_expired_mfa_data(
    session: Session,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    current = settings or get_settings()
    instant = now or datetime.now(UTC)
    batch_size = max(1, min(current.auth_cleanup_batch_size, 5000))
    return {
        "mfa_enrollments": _delete_in_chunks(
            session,
            model=MfaEnrollment,
            predicate=MfaEnrollment.expires_at <= instant,
            batch_size=batch_size,
        ),
        "mfa_challenges": _delete_in_chunks(
            session,
            model=MfaChallenge,
            predicate=MfaChallenge.expires_at <= instant,
            batch_size=batch_size,
        ),
        "mfa_recovery_codes": _delete_in_chunks(
            session,
            model=MfaRecoveryCode,
            predicate=MfaRecoveryCode.consumed_at < instant - timedelta(days=30),
            batch_size=batch_size,
        ),
    }
