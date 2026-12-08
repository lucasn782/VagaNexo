"""In-memory application tracker; caller supplies a trusted authenticated owner."""

import threading
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal, Protocol


class Stage(StrEnum):
    DRAFT = "draft"
    APPLIED = "applied"
    INTERVIEW = "interview"
    CLOSED = "closed"


TRANSITIONS = {
    Stage.DRAFT: {Stage.APPLIED, Stage.CLOSED},
    Stage.APPLIED: {Stage.INTERVIEW, Stage.CLOSED},
    Stage.INTERVIEW: {Stage.CLOSED},
    Stage.CLOSED: set(),
}


class TrackerError(Exception):
    """Generic sanitized tracker error."""


class TrackerNotFound(TrackerError):
    """Missing or inaccessible resource."""


class InvalidTransition(TrackerError):
    """Unsupported stage change."""


class ReferenceAuthorizer(Protocol):
    def allows(self, owner: uuid.UUID, reference: uuid.UUID) -> bool: ...

    def resolve_review(
        self, owner: uuid.UUID, reference: uuid.UUID
    ) -> "ReviewReference | None": ...


@dataclass(frozen=True, slots=True)
class Transition:
    source: Stage
    destination: Stage
    at: datetime


@dataclass(frozen=True, slots=True)
class ReviewReference:
    id: uuid.UUID
    kind: Literal["matching", "resume_suggestion"]
    author: uuid.UUID


@dataclass(frozen=True, slots=True)
class Application:
    id: uuid.UUID
    owner: uuid.UUID
    job_id: uuid.UUID
    stage: Stage
    history: tuple[Transition, ...] = ()
    reviewed_reference: ReviewReference | None = None


class MemoryTracker:
    """Process-local, non-durable repository; no provider or network calls."""

    def __init__(self, reference_authorizer: ReferenceAuthorizer) -> None:
        self._items: dict[uuid.UUID, Application] = {}
        self._authorize = reference_authorizer
        self._lock = threading.RLock()

    @staticmethod
    def _owner(owner: uuid.UUID) -> None:
        if not isinstance(owner, uuid.UUID):
            raise TrackerError("authenticated owner required")

    def create(self, owner: uuid.UUID, job_id: uuid.UUID) -> Application:
        self._owner(owner)
        if not isinstance(job_id, uuid.UUID) or not self._authorize.allows(owner, job_id):
            raise TrackerNotFound("job not found")
        application = Application(uuid.uuid4(), owner, job_id, Stage.DRAFT)
        with self._lock:
            self._items[application.id] = application
        return application

    def get(self, owner: uuid.UUID, application_id: uuid.UUID) -> Application:
        self._owner(owner)
        with self._lock:
            item = self._items.get(application_id)
            if item is None or item.owner != owner:
                raise TrackerNotFound("application not found")
            return item

    def list(self, owner: uuid.UUID) -> tuple[Application, ...]:
        self._owner(owner)
        with self._lock:
            return tuple(item for item in self._items.values() if item.owner == owner)

    def transition(
        self, owner: uuid.UUID, application_id: uuid.UUID, destination: Stage
    ) -> Application:
        with self._lock:
            item = self.get(owner, application_id)
            if not isinstance(destination, Stage):
                raise InvalidTransition("invalid stage transition")
            if destination == item.stage:
                return item
            if destination not in TRANSITIONS[item.stage]:
                raise InvalidTransition("invalid stage transition")
            updated = replace(
                item,
                stage=destination,
                history=(*item.history, Transition(item.stage, destination, datetime.now(UTC))),
            )
            self._items[application_id] = updated
            return updated

    def attach(
        self, owner: uuid.UUID, application_id: uuid.UUID, reference_id: uuid.UUID
    ) -> Application:
        with self._lock:
            item = self.get(owner, application_id)
            reference = (
                self._authorize.resolve_review(owner, reference_id)
                if isinstance(reference_id, uuid.UUID)
                else None
            )
            if (
                not isinstance(reference, ReviewReference)
                or reference.id != reference_id
                or reference.author != owner
                or reference.kind not in {"matching", "resume_suggestion"}
            ):
                raise TrackerNotFound("reference not found")
            updated = replace(item, reviewed_reference=reference)
            self._items[application_id] = updated
            return updated
