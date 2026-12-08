"""Tracker operates independently of AI, network and durable storage."""

import uuid

import pytest

from app.applications.tracker import (
    InvalidTransition,
    MemoryTracker,
    ReviewReference,
    Stage,
    TrackerNotFound,
)

OWNER, OTHER, JOB, REFERENCE = (uuid.UUID(int=i) for i in (1, 2, 3, 4))


class Allowed:
    def __init__(self) -> None:
        self.calls: list[tuple[uuid.UUID, uuid.UUID]] = []

    def allows(self, owner: uuid.UUID, reference: uuid.UUID) -> bool:
        self.calls.append((owner, reference))
        return owner == OWNER and reference in {JOB, REFERENCE}

    def resolve_review(self, owner: uuid.UUID, reference: uuid.UUID) -> ReviewReference | None:
        self.calls.append((owner, reference))
        return (
            ReviewReference(reference, "resume_suggestion", owner)
            if owner == OWNER and reference == REFERENCE
            else None
        )


def test_create_list_read_transition_and_repeat() -> None:
    tracker = MemoryTracker(Allowed())
    item = tracker.create(OWNER, JOB)
    assert tracker.get(OWNER, item.id) == item
    assert tracker.list(OWNER) == (item,) and tracker.list(OTHER) == ()
    updated = tracker.transition(OWNER, item.id, Stage.APPLIED)
    assert updated.history[0].source == Stage.DRAFT
    assert updated.history[0].destination == Stage.APPLIED
    assert updated.history[0].at.utcoffset().total_seconds() == 0
    assert tracker.transition(OWNER, item.id, Stage.APPLIED) == updated
    reference = ReviewReference(REFERENCE, "resume_suggestion", OWNER)
    assert tracker.attach(OWNER, item.id, REFERENCE).reviewed_reference == reference


def test_foreign_and_invalid_actions_preserve_history() -> None:
    permission = Allowed()
    tracker = MemoryTracker(permission)
    item = tracker.create(OWNER, JOB)
    for operation in (
        lambda: tracker.get(OTHER, item.id),
        lambda: tracker.transition(OTHER, item.id, Stage.CLOSED),
        lambda: tracker.attach(OTHER, item.id, REFERENCE),
    ):
        with pytest.raises(TrackerNotFound):
            operation()
    assert len(permission.calls) == 1  # foreign request never resolves the reference
    with pytest.raises(InvalidTransition):
        tracker.transition(OWNER, item.id, Stage.INTERVIEW)
    with pytest.raises(TrackerNotFound):
        tracker.attach(OWNER, item.id, uuid.uuid4())
    with pytest.raises(TrackerNotFound):
        tracker.create(OWNER, uuid.uuid4())
    assert tracker.get(OWNER, item.id) == item and not item.history


def test_reference_resolver_failure_does_not_change_application() -> None:
    class Broken(Allowed):
        def resolve_review(self, owner: uuid.UUID, reference: uuid.UUID) -> ReviewReference | None:
            raise RuntimeError("synthetic failure")

    tracker = MemoryTracker(Broken())
    item = tracker.create(OWNER, JOB)
    with pytest.raises(RuntimeError):
        tracker.attach(OWNER, item.id, REFERENCE)
    assert tracker.get(OWNER, item.id) == item
