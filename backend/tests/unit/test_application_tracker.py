"""Synthetic domain tests for ownership, transition rules, and idempotence."""

import uuid

import pytest

from app.applications.tracker import (
    InvalidTransition,
    MemoryTracker,
    Stage,
    TrackerError,
    TrackerNotFound,
)

OWNER, OTHER = uuid.UUID(int=1), uuid.UUID(int=2)


def test_create_list_read_transition_and_repeat() -> None:
    tracker = MemoryTracker()
    item = tracker.create(OWNER, "Vaga fictícia", "Empresa fictícia")
    assert tracker.get(OWNER, item.id) == item
    assert tracker.list(OWNER) == (item,)
    assert tracker.list(OTHER) == ()

    updated = tracker.transition(OWNER, item.id, Stage.APPLIED)
    assert updated.history[0].source == Stage.DRAFT
    assert updated.history[0].destination == Stage.APPLIED
    assert updated.history[0].at.utcoffset().total_seconds() == 0
    assert tracker.transition(OWNER, item.id, Stage.APPLIED) == updated


def test_foreign_owner_and_invalid_transition_do_not_change_state() -> None:
    tracker = MemoryTracker()
    item = tracker.create(OWNER, "Vaga fictícia", "Empresa fictícia")

    with pytest.raises(TrackerNotFound):
        tracker.get(OTHER, item.id)
    with pytest.raises(TrackerNotFound):
        tracker.transition(OTHER, item.id, Stage.CLOSED)
    with pytest.raises(InvalidTransition):
        tracker.transition(OWNER, item.id, Stage.INTERVIEW)

    assert tracker.get(OWNER, item.id) == item
    assert not item.history


@pytest.mark.parametrize("title,company", [("", "Empresa"), ("Vaga", "  ")])
def test_blank_application_fields_are_rejected(title: str, company: str) -> None:
    with pytest.raises(TrackerError):
        MemoryTracker().create(OWNER, title, company)


def test_closed_stage_has_no_forward_transition() -> None:
    tracker = MemoryTracker()
    item = tracker.create(OWNER, "Vaga fictícia", "Empresa fictícia")
    closed = tracker.transition(OWNER, item.id, Stage.CLOSED)
    with pytest.raises(InvalidTransition):
        tracker.transition(OWNER, item.id, Stage.APPLIED)
    assert tracker.get(OWNER, item.id) == closed
