"""Pure synthetic domain rules for application tracking; no AI or network access."""

import threading
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum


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
    """Sanitized application-tracker domain error."""


class TrackerNotFound(TrackerError):
    """Missing or inaccessible application."""


class InvalidTransition(TrackerError):
    """Unsupported application-stage change."""


def validate_transition(source: Stage, destination: Stage) -> None:
    if (
        not isinstance(source, Stage)
        or not isinstance(destination, Stage)
        or (source != destination and destination not in TRANSITIONS[source])
    ):
        raise InvalidTransition("invalid stage transition")


@dataclass(frozen=True, slots=True)
class Transition:
    source: Stage
    destination: Stage
    at: datetime


@dataclass(frozen=True, slots=True)
class Application:
    id: uuid.UUID
    owner: uuid.UUID
    job_title: str
    company: str
    stage: Stage
    history: tuple[Transition, ...] = ()


class MemoryTracker:
    """Process-local synthetic repository; it never calls providers or services."""

    def __init__(self) -> None:
        self._items: dict[uuid.UUID, Application] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _text(value: str) -> str:
        if not isinstance(value, str):
            raise TrackerError("application fields must be text")
        normalized = value.strip()
        if not normalized or len(normalized) > 120:
            raise TrackerError("application fields are invalid")
        return normalized

    def create(self, owner: uuid.UUID, job_title: str, company: str) -> Application:
        if not isinstance(owner, uuid.UUID):
            raise TrackerError("authenticated owner required")
        application = Application(
            id=uuid.uuid4(),
            owner=owner,
            job_title=self._text(job_title),
            company=self._text(company),
            stage=Stage.DRAFT,
        )
        with self._lock:
            self._items[application.id] = application
        return application

    def get(self, owner: uuid.UUID, application_id: uuid.UUID) -> Application:
        if not isinstance(owner, uuid.UUID):
            raise TrackerError("authenticated owner required")
        with self._lock:
            item = self._items.get(application_id)
            if item is None or item.owner != owner:
                raise TrackerNotFound("application not found")
            return item

    def list(self, owner: uuid.UUID) -> tuple[Application, ...]:
        if not isinstance(owner, uuid.UUID):
            raise TrackerError("authenticated owner required")
        with self._lock:
            return tuple(item for item in self._items.values() if item.owner == owner)

    def transition(
        self, owner: uuid.UUID, application_id: uuid.UUID, destination: Stage
    ) -> Application:
        with self._lock:
            item = self.get(owner, application_id)
            validate_transition(item.stage, destination)
            if destination == item.stage:
                return item
            updated = replace(
                item,
                stage=destination,
                history=(
                    *item.history,
                    Transition(item.stage, destination, datetime.now(UTC)),
                ),
            )
            self._items[application_id] = updated
            return updated
