"""Owner-scoped tracker; PostgreSQL row locks serialize transitions."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.applications.tracker import TRANSITIONS, InvalidTransition, Stage, TrackerNotFound
from app.models.application import ApplicationRecord, ApplicationTransition


class PersistentTracker:
    def __init__(self, session: Session, owner: uuid.UUID) -> None:
        self.session = session
        self.owner = owner

    def get(self, application_id: uuid.UUID, *, lock: bool = False) -> ApplicationRecord:
        query = select(ApplicationRecord).where(
            ApplicationRecord.id == application_id, ApplicationRecord.owner_id == self.owner
        )
        if lock:
            query = query.with_for_update()
        item = self.session.scalar(query)
        if item is None:
            raise TrackerNotFound("application not found")
        return item

    def list(self) -> list[ApplicationRecord]:
        return list(
            self.session.scalars(
                select(ApplicationRecord)
                .where(ApplicationRecord.owner_id == self.owner)
                .order_by(ApplicationRecord.created_at.desc(), ApplicationRecord.id.desc())
                .limit(100)
            )
        )

    def create(self, title: str, company: str) -> ApplicationRecord:
        item = ApplicationRecord(
            owner_id=self.owner, job_title=title, company=company, stage=Stage.DRAFT.value
        )
        self.session.add(item)
        try:
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
        return self.get(item.id)

    def transition(self, application_id: uuid.UUID, destination: Stage) -> ApplicationRecord:
        try:
            item = self.get(application_id, lock=True)
            source = Stage(item.stage)
            if source != destination:
                if destination not in TRANSITIONS[source]:
                    raise InvalidTransition("invalid stage transition")
                item.history.append(
                    ApplicationTransition(
                        sequence=len(item.history) + 1,
                        source=source.value,
                        destination=destination.value,
                    )
                )
                item.stage = destination.value
            self.session.commit()
            return self.get(application_id)
        except Exception:
            self.session.rollback()
            raise
