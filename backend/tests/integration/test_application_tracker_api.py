"""Tracker API contract against the existing dedicated PostgreSQL fixtures.

Requires the suite's authorized dedicated database; never run against shared data.
"""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.dependencies import get_rate_limiter
from app.auth.rate_limit import InMemoryRateLimiter
from app.auth.service import AuthService
from app.database.dependencies import get_db
from app.main import create_app


def test_tracker_owner_guards_and_history(client: TestClient, db_session: Session) -> None:
    limiter = InMemoryRateLimiter(max_attempts=50, window_seconds=300)
    AuthService(db_session, rate_limiter=limiter).create_user(
        email="tracker-other@example.com", password="FictionalPassword123!"
    )
    other_app = create_app()
    other_app.dependency_overrides[get_db] = lambda: db_session
    other_app.dependency_overrides[get_rate_limiter] = lambda: limiter
    with TestClient(other_app) as other:
        login = other.post(
            "/api/v1/auth/login",
            json={"email": "tracker-other@example.com", "password": "FictionalPassword123!"},
        )
        assert login.status_code == 200
        other.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        created = client.post(
            "/api/v1/applications", json={"job_title": "Vaga fictícia", "company": "Empresa"}
        )
        assert created.status_code == 201
        item = created.json()
        path = f"/api/v1/applications/{item['id']}"
        assert any(row["id"] == item["id"] for row in client.get("/api/v1/applications").json())
        assert all(row["id"] != item["id"] for row in other.get("/api/v1/applications").json())
        assert other.get(path).status_code == 404
        assert other.patch(path + "/stage", json={"stage": "closed"}).status_code == 404
        assert client.patch(path + "/stage", json={"stage": "interview"}).status_code == 409
        unchanged = client.get(path).json()
        assert unchanged["stage"] == "draft" and unchanged["history"] == []
        changed = client.patch(path + "/stage", json={"stage": "applied"})
        assert changed.status_code == 200
        assert len(changed.json()["history"]) == 1
        repeated = client.patch(path + "/stage", json={"stage": "applied"})
        assert repeated.status_code == 200 and len(repeated.json()["history"]) == 1
        fresh = client.get(path).json()
        assert fresh["stage"] == "applied"
        assert fresh["history"][0]["source"] == "draft"
        assert fresh["history"][0]["destination"] == "applied"


def test_tracker_csrf_and_origin(client: TestClient) -> None:
    created = client.post(
        "/api/v1/applications", json={"job_title": "Vaga fictícia", "company": "Empresa"}
    )
    assert created.status_code == 201
    path = f"/api/v1/applications/{created.json()['id']}"
    old_csrf = client.headers.pop("X-CSRF-Token")
    try:
        payload = {"job_title": "Vaga fictícia", "company": "Empresa"}
        assert client.post("/api/v1/applications", json=payload).status_code == 403
        assert client.patch(path + "/stage", json={"stage": "applied"}).status_code == 403
        client.headers["X-CSRF-Token"] = old_csrf
        response = client.post(
            "/api/v1/applications", json=payload, headers={"Origin": "https://invalid.example"}
        )
        assert response.status_code == 403
        response = client.patch(
            path + "/stage",
            json={"stage": "applied"},
            headers={"Origin": "https://invalid.example"},
        )
        assert response.status_code == 403
        unchanged = client.get(path).json()
        assert unchanged["stage"] == "draft" and unchanged["history"] == []
    finally:
        client.headers["X-CSRF-Token"] = old_csrf
