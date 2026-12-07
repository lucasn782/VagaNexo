"""Unit tests of tracker transaction orchestration; no database connection."""

import uuid
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from app.applications.persistent import PersistentTracker
from app.applications.tracker import InvalidTransition, Stage, TrackerNotFound
from app.models.application import ApplicationRecord


def test_transition_uses_owner_and_lock_and_commits_history() -> None:
    owner, identifier = uuid.uuid4(), uuid.uuid4()
    item = ApplicationRecord(
        id=identifier, owner_id=owner, job_title="Vaga", company="Empresa", stage="draft"
    )
    session = MagicMock()
    session.scalar.return_value = item
    result = PersistentTracker(session, owner).transition(identifier, Stage.APPLIED)
    assert result.stage == "applied"
    assert [(h.source, h.destination, h.sequence) for h in item.history] == [
        ("draft", "applied", 1)
    ]
    query = session.scalar.call_args_list[0].args[0]
    sql = str(query.compile(dialect=postgresql.dialect()))
    assert "applications.owner_id" in sql and "FOR UPDATE" in sql
    session.commit.assert_called_once()


def test_repeat_invalid_and_foreign() -> None:
    session = MagicMock()
    owner, identifier = uuid.uuid4(), uuid.uuid4()
    item = ApplicationRecord(
        id=identifier, owner_id=owner, job_title="Vaga", company="Empresa", stage="draft"
    )
    session.scalar.return_value = item
    service = PersistentTracker(session, owner)
    service.transition(identifier, Stage.DRAFT)
    assert not item.history
    with pytest.raises(InvalidTransition):
        service.transition(identifier, Stage.INTERVIEW)
    assert item.stage == "draft" and not item.history
    session.scalar.return_value = None
    with pytest.raises(TrackerNotFound):
        service.transition(identifier, Stage.CLOSED)
    assert session.rollback.call_count == 2


def test_commit_failure_rolls_back() -> None:
    session = MagicMock()
    session.scalar.return_value = ApplicationRecord(
        job_title="Vaga", company="Empresa", stage="draft"
    )
    session.commit.side_effect = RuntimeError("synthetic")
    with pytest.raises(RuntimeError):
        PersistentTracker(session, uuid.uuid4()).transition(uuid.uuid4(), Stage.APPLIED)
    session.rollback.assert_called_once()
