"""Check the mounted router rejects a request without a session cookie."""

from unittest.mock import MagicMock
from uuid import UUID

from fastapi.testclient import TestClient

from app.auth.dependencies import get_auth_service
from app.auth.security import hash_token
from app.database.dependencies import get_db
from app.main import create_app
from app.models.auth_session import AuthSession
from app.models.user import User


def test_no_session_rejected_before_database_use() -> None:
    app = create_app()
    db = MagicMock()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_auth_service] = lambda: MagicMock()
    with TestClient(app) as client:
        assert client.get("/api/v1/applications").status_code == 401
        assert (
            client.post(
                "/api/v1/applications", json={"job_title": "Vaga", "company": "Empresa"}
            ).status_code
            == 401
        )
    db.scalar.assert_not_called()


def test_csrf_and_origin_reject_before_tracker(monkeypatch) -> None:
    app = create_app()
    auth = MagicMock()
    auth.get_active_session.return_value = (
        AuthSession(csrf_token_hash=hash_token("fictional-csrf")),
        User(id=UUID(int=1), status="active", is_active=True),
    )
    app.dependency_overrides[get_db] = lambda: MagicMock()
    app.dependency_overrides[get_auth_service] = lambda: auth
    tracker = MagicMock()
    monkeypatch.setattr("app.api.routes.applications.PersistentTracker", tracker)
    payload = {"job_title": "Vaga fictícia", "company": "Empresa"}
    with TestClient(app) as client:
        client.cookies.set("vaganexo_session", "fictional-session")
        assert client.post("/api/v1/applications", json=payload).status_code == 403
        assert (
            client.post(
                "/api/v1/applications",
                json=payload,
                headers={"origin": "https://invalid.example", "x-csrf-token": "fictional-csrf"},
            ).status_code
            == 403
        )
    tracker.assert_not_called()
