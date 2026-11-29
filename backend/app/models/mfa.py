from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.mixins import UUIDPrimaryKeyMixin


class MfaCredential(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "mfa_credentials"
    __table_args__ = (CheckConstraint("last_used_step >= 0", name="mfa_step_nonnegative"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_version: Mapped[int]
    last_used_step: Mapped[int] = mapped_column(BigInteger)
    enabled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MfaEnrollment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "mfa_enrollments"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    session_id: Mapped[UUID] = mapped_column(
        ForeignKey("auth_sessions.id", ondelete="CASCADE"), index=True
    )
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_version: Mapped[int]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class MfaChallenge(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "mfa_challenges"
    __table_args__ = (CheckConstraint("failed_attempts >= 0", name="mfa_attempts_nonnegative"),)

    credential_id: Mapped[UUID] = mapped_column(
        ForeignKey("mfa_credentials.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    failed_attempts: Mapped[int] = mapped_column(default=0)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MfaRecoveryCode(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "mfa_recovery_codes"

    credential_id: Mapped[UUID] = mapped_column(
        ForeignKey("mfa_credentials.id", ondelete="CASCADE"), index=True
    )
    generation_id: Mapped[UUID]
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
