"""Standalone fictional application tracking; no AI or external submission."""

import uuid

from app.applications.tracker import MemoryTracker, ReviewReference, Stage


class FictionalReferences:
    def allows(self, owner: uuid.UUID, reference: uuid.UUID) -> bool:
        return owner == uuid.UUID(int=1) and reference == uuid.UUID(int=2)

    def resolve_review(self, owner: uuid.UUID, reference: uuid.UUID) -> ReviewReference | None:
        return None


def main() -> None:
    owner, job = uuid.UUID(int=1), uuid.UUID(int=2)
    tracker = MemoryTracker(FictionalReferences())
    item = tracker.create(owner, job)
    item = tracker.transition(owner, item.id, Stage.APPLIED)
    print(
        f"Etapa: {item.stage.value}; histórico: {item.history[0].source.value}"
        f" -> {item.history[0].destination.value}"
    )


if __name__ == "__main__":
    main()
