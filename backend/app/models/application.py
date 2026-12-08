"""Persistent application tracker records."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.mixins import UUIDPrimaryKeyMixin


class ApplicationRecord(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "applications"
    __table_args__ = (
        CheckConstraint("stage IN ('draft', 'applied', 'interview', 'closed')", name="valid_stage"),
        Index("ix_applications_owner_created", "owner_id", "created_at", "id"),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    job_title: Mapped[str] = mapped_column(String(120), nullable=False)
    company: Mapped[str] = mapped_column(String(120), nullable=False)
    stage: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    history: Mapped[list["ApplicationTransition"]] = relationship(
        cascade="all, delete-orphan", order_by="ApplicationTransition.sequence", lazy="selectin"
    )


class ApplicationTransition(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "application_transitions"
    __table_args__ = (
        CheckConstraint(
            "source IN ('draft', 'applied', 'interview', 'closed')", name="valid_source"
        ),
        CheckConstraint(
            "destination IN ('draft', 'applied', 'interview', 'closed')", name="valid_destination"
        ),
        Index(
            "ix_application_transitions_application_sequence",
            "application_id",
            "sequence",
            unique=True,
        ),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("applications.id", ondelete="CASCADE")
    )
    sequence: Mapped[int] = mapped_column(nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    destination: Mapped[str] = mapped_column(String(16), nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
