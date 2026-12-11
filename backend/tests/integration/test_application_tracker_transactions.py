"""PostgreSQL transaction proofs; requires the authorized dedicated test fixtures."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session

from app.applications.persistent import PersistentTracker
from app.applications.tracker import Stage
from app.auth.dependencies import get_rate_limiter
from app.auth.rate_limit import InMemoryRateLimiter
from app.auth.service import AuthService
from app.database.dependencies import get_db
from app.main import create_app
from app.models.user import User


def _owner(session: Session) -> UUID:
    user = session.scalar(select(User).where(User.email == "default-test@example.com"))
    assert user is not None
    return user.id


def test_flush_failure_rolls_back_stage_and_history(
    client: TestClient, db_session: Session, test_engine: Engine
) -> None:
    created = client.post(
        "/api/v1/applications", json={"job_title": "Vaga fictícia", "company": "Empresa"}
    )
    assert created.status_code == 201
    item_id, owner = UUID(created.json()["id"]), _owner(db_session)

    class ForcedFailure(Exception):
        pass

    with Session(test_engine, expire_on_commit=False) as session:

        def fail_after_flush(current: Session) -> None:
            current.flush()
            raise ForcedFailure

        event.listen(session, "before_commit", fail_after_flush)
        with pytest.raises(ForcedFailure):
            PersistentTracker(session, owner).transition(item_id, Stage.APPLIED)
    with Session(test_engine) as verification:
        persisted = PersistentTracker(verification, owner).get(item_id)
        assert persisted.stage == "draft" and persisted.history == []


def test_concurrent_repeat_serializes_with_one_history_event(
    client: TestClient, db_session: Session, test_engine: Engine
) -> None:
    created = client.post(
        "/api/v1/applications", json={"job_title": "Vaga fictícia", "company": "Empresa"}
    )
    assert created.status_code == 201
    item_id, owner = UUID(created.json()["id"]), _owner(db_session)
    first_locked, second_attempted, release = Event(), Event(), Event()

    def first() -> str:
        with Session(test_engine, expire_on_commit=False) as session:

            def hold_commit(_session: Session) -> None:
                first_locked.set()
                if not release.wait(10):
                    raise TimeoutError("second transaction did not reach the lock")

            event.listen(session, "before_commit", hold_commit, once=True)
            return PersistentTracker(session, owner).transition(item_id, Stage.APPLIED).stage

    def second() -> str:
        if not first_locked.wait(10):
            raise TimeoutError("first transaction did not acquire the lock")
        with Session(test_engine, expire_on_commit=False) as session:
            connection = session.connection()

            def observe(_conn, _cursor, statement, _parameters, _context, _many) -> None:
                if "FOR UPDATE" in statement.upper():
                    second_attempted.set()

            event.listen(connection, "before_cursor_execute", observe)
            return PersistentTracker(session, owner).transition(item_id, Stage.APPLIED).stage

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_result = pool.submit(first)
        second_result = pool.submit(second)
        try:
            assert second_attempted.wait(10), "second transaction did not attempt the lock"
            assert not second_result.done()
        finally:
            release.set()
        assert first_result.result(timeout=10) == "applied"
        assert second_result.result(timeout=10) == "applied"
    with Session(test_engine) as verification:
        persisted = PersistentTracker(verification, owner).get(item_id)
        assert persisted.stage == "applied"
        assert [(row.source, row.destination) for row in persisted.history] == [
            ("draft", "applied")
        ]


def test_application_recreated_with_new_sessions_recovers_history(
    db_session: Session, test_engine: Engine
) -> None:
    email, password = "tracker-restart@example.com", "FictionalPassword123!"
    AuthService(db_session, rate_limiter=InMemoryRateLimiter()).create_user(
        email=email, password=password
    )
    db_session.close()

    def build_app():
        app = create_app()

        def sessions() -> Iterator[Session]:
            with Session(test_engine, expire_on_commit=False) as session:
                yield session

        app.dependency_overrides[get_db] = sessions
        app.dependency_overrides[get_rate_limiter] = lambda: InMemoryRateLimiter()
        return app

    def login(browser: TestClient) -> None:
        response = browser.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert response.status_code == 200
        browser.headers["X-CSRF-Token"] = response.json()["csrf_token"]

    with TestClient(build_app()) as browser:
        login(browser)
        response = browser.post(
            "/api/v1/applications", json={"job_title": "Vaga fictícia", "company": "Empresa"}
        )
        assert response.status_code == 201
        path = f"/api/v1/applications/{response.json()['id']}"
        assert browser.patch(path + "/stage", json={"stage": "applied"}).status_code == 200
    test_engine.dispose()
    with TestClient(build_app()) as browser:
        login(browser)
        response = browser.get(path)
        assert response.status_code == 200
        assert response.json()["stage"] == "applied"
        assert [(h["source"], h["destination"]) for h in response.json()["history"]] == [
            ("draft", "applied")
        ]
