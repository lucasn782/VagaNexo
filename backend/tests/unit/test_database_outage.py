from __future__ import annotations

import socket
from collections.abc import Iterator

from fastapi.testclient import TestClient
from psycopg import OperationalError as PsycopgOperationalError
from psycopg.errors import DeadlockDetected, QueryCanceled
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.exc import OperationalError, TimeoutError
from sqlalchemy.orm import Session

from app.auth.dependencies import get_rate_limiter
from app.auth.rate_limit import InMemoryRateLimiter
from app.core.config import Settings
from app.database import session as database_session
from app.database.dependencies import get_db
from app.main import _is_transient_database_unavailable, app


def test_connection_failure_returns_generic_service_unavailable() -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    engine = create_engine(
        URL.create(
            "postgresql+psycopg",
            username="synthetic",
            password="synthetic",
            host="127.0.0.1",
            port=port,
            database="unavailable_test_target",
        ),
        connect_args={"connect_timeout": 1},
        pool_pre_ping=True,
    )

    def unavailable_db() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = unavailable_db
    app.dependency_overrides[get_rate_limiter] = lambda: InMemoryRateLimiter(max_attempts=5)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.post(
                "/api/v1/auth/login",
                json={"email": "synthetic@example.test", "password": "Synthetic-Test-2048!"},
            )
        assert response.status_code == 503
        assert response.json() == {"detail": "service temporarily unavailable"}
        assert response.headers["retry-after"] == "1"
        assert "password" not in response.text.lower()
        assert "postgres" not in response.text.lower()
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_transient_database_classifier_does_not_hide_deadlocks() -> None:
    connect_failure = OperationalError(
        "SELECT 1", {}, PsycopgOperationalError("connection refused")
    )
    deadlock = OperationalError("SELECT 1", {}, DeadlockDetected("deadlock detected"))
    query_timeout = OperationalError("SELECT pg_sleep(10)", {}, QueryCanceled("statement timeout"))

    assert _is_transient_database_unavailable(connect_failure)
    assert _is_transient_database_unavailable(TimeoutError("connection pool exhausted"))
    assert _is_transient_database_unavailable(query_timeout)
    assert not _is_transient_database_unavailable(deadlock)


def test_database_engine_uses_bounded_timeout_settings(monkeypatch) -> None:
    settings = Settings(
        database_url="postgresql+psycopg://synthetic:synthetic@127.0.0.1/db",
        database_connect_timeout_seconds=3,
        database_pool_timeout_seconds=4,
        database_statement_timeout_ms=6000,
        database_lock_timeout_ms=1500,
    )
    captured: dict[str, object] = {}

    def fake_create_engine(url: str, **kwargs: object) -> object:
        captured["url"] = url
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(database_session, "get_settings", lambda: settings)
    monkeypatch.setattr(database_session, "create_engine", fake_create_engine)

    database_session.create_db_engine()

    assert captured["pool_pre_ping"] is True
    assert captured["pool_timeout"] == 4
    assert captured["connect_args"] == {
        "connect_timeout": 3,
        "options": "-c statement_timeout=6000 -c lock_timeout=1500",
    }
