"""Test-only ASGI entry using real auth/session logic and a synthetic query collaborator."""

import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from typing import Annotated, Any, cast

import pytest
from examples.resume_flow import JOB, JOB_OUTPUT
from examples.synthetic_access import DOCUMENT, OTHER, OTHER_PROFILE, OWNER, PROFILE, FixtureSession
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai.isolated_resume_entry import isolated_resume_suggestions
from app.ai.provider import TextGenerationError
from app.ai.resume_intelligence import ResumeIntelligence
from app.ai.service import ProviderConfig, build_text_service
from app.ai.synthetic_authorized_resume import FictionalSource, SyntheticAuthorizedResume
from app.auth.dependencies import get_auth_service, get_current_active_user, require_csrf_user
from app.auth.exceptions import AuthError
from app.auth.rate_limit import InMemoryRateLimiter
from app.auth.security import hash_token
from app.auth.service import AuthService
from app.core.config import Settings
from app.models.auth_session import AuthSession
from app.models.candidate_profile import CandidateProfile
from app.models.enums import ParsingStatus
from app.models.resume_extraction import ResumeExtraction
from app.models.user import User
from app.profile.exceptions import ProfileEngineError
from app.resume_import.exceptions import ResumeImportError
from app.resume_import.storage import ResumeStorage

TOKEN = "synthetic-session-token"
CSRF = "synthetic-csrf-token"


class SessionRows(FixtureSession):
    def __init__(self) -> None:
        super().__init__()
        now = datetime.now(UTC)
        self.auth_session = AuthSession(
            id=uuid.UUID(int=31),
            user_id=OWNER,
            token_hash=hash_token(TOKEN),
            csrf_token_hash=hash_token(CSRF),
            expires_at=now + timedelta(hours=1),
            last_seen_at=now,
            revoked_at=None,
        )
        self.user = User(id=OWNER, status="active", is_active=True, password_reset_required=False)
        self.closed = False
        self.extraction_present = True
        self.extracted_key = f"extracted/{PROFILE}/{DOCUMENT}.txt"
        self.extracted_text = "Criei relatórios em Python."

    def __enter__(self) -> Any:
        self.closed = False
        return self

    def __exit__(self, *_: Any) -> None:
        self.closed = True

    def scalar(self, statement: Any) -> Any:
        entity = statement.column_descriptions[0]["entity"]
        params = statement.compile().params
        if entity is AuthSession:
            return (
                self.auth_session
                if params.get("token_hash_1") == self.auth_session.token_hash
                else None
            )
        if entity is User:
            return self.user if params.get("id_1") == self.user.id else None
        if (
            entity is CandidateProfile
            and statement.column_descriptions[0]["name"] == "CandidateProfile"
        ):
            if params.get("id_1") == PROFILE and params.get("user_id_1") == OWNER:
                return SimpleNamespace(
                    professional_headline="Analista fictício",
                    skills=[SimpleNamespace(name="Python")],
                )
            return None
        if entity is ResumeExtraction:
            return (
                SimpleNamespace(
                    extracted_storage_key=self.extracted_key, extracted_text=self.extracted_text
                )
                if self.extraction_present and params.get("resume_document_id_1") == DOCUMENT
                else None
            )
        return super().scalar(statement)


class MemoryStorage:
    extracted_dir = "extracted"
    canonical_extracted_key = ResumeStorage.canonical_extracted_key
    owned_extracted_key = ResumeStorage.owned_extracted_key

    def __init__(self) -> None:
        self.read_count = 0
        self.fail = False
        self.content = "Criei relatórios em Python.".encode()

    @contextmanager
    def open_file(self, key: str) -> Any:
        self.read_count += 1
        if self.fail:
            raise OSError("synthetic storage failure")
        with BytesIO(self.content) as handle:
            yield handle


@pytest.fixture
def client_context() -> Any:
    import json

    session = SessionRows()
    source = FictionalSource()
    storage = MemoryStorage()
    settings = Settings.model_construct()
    auth = AuthService(session, settings=settings, rate_limiter=InMemoryRateLimiter())  # type: ignore[arg-type]
    output = {
        "rewrites": [
            {
                "section_id": "s1",
                "excerpt": "Python",
                "suggestion": "Usei Python.",
                "requirement_index": 0,
            }
        ],
        "gaps": [],
    }
    provider = build_text_service(ProviderConfig("fake", "test"), fake_response=json.dumps(output))
    flow = SyntheticAuthorizedResume(
        session=session,
        source=source,
        intelligence=ResumeIntelligence(provider),
        policy="synthetic-only",
    )
    app = FastAPI()
    app.dependency_overrides[get_auth_service] = lambda: auth

    @app.exception_handler(AuthError)
    async def auth_error(_: Request, error: AuthError) -> JSONResponse:
        return JSONResponse({"detail": error.detail}, status_code=error.status_code)

    @app.exception_handler(ProfileEngineError)
    async def profile_error(_: Request, error: ProfileEngineError) -> JSONResponse:
        return JSONResponse({"detail": error.detail}, status_code=error.status_code)

    @app.exception_handler(ResumeImportError)
    async def import_error(_: Request, error: ResumeImportError) -> JSONResponse:
        return JSONResponse({"detail": error.detail}, status_code=error.status_code)

    @app.exception_handler(TextGenerationError)
    async def ai_error(_: Request, error: TextGenerationError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=422)

    @app.post("/isolated/{profile_id}/{document_id}")
    async def endpoint(
        profile_id: uuid.UUID,
        document_id: uuid.UUID,
        actor: Annotated[User, Depends(get_current_active_user)],
        _: Annotated[User, Depends(require_csrf_user)],
    ) -> Any:
        return (await flow.suggest(actor, profile_id, document_id)).model_dump()

    @app.post("/isolated-read/{profile_id}/{document_id}")
    async def read_endpoint(
        profile_id: uuid.UUID,
        document_id: uuid.UUID,
        actor: Annotated[User, Depends(get_current_active_user)],
        _: Annotated[User, Depends(require_csrf_user)],
    ) -> Any:
        result = await isolated_resume_suggestions(
            actor=actor,
            profile_id=profile_id,
            document_id=document_id,
            session_factory=lambda: cast(Session, session),
            storage=cast(ResumeStorage, storage),
            intelligence=ResumeIntelligence(provider),
            policy="synthetic-only",
            job=JOB,
            requirements=JOB_OUTPUT,
        )
        return result.model_dump()

    client_storage = storage

    with TestClient(app) as client:
        yield client, session, source, client_storage


def send(
    client: TestClient,
    *,
    cookie: str | None = TOKEN,
    csrf: str = CSRF,
    profile: uuid.UUID = PROFILE,
    document: uuid.UUID = DOCUMENT,
    origin: str = "http://localhost:3000",
) -> Any:
    client.cookies.clear()
    if cookie:
        client.cookies.set("vaganexo_session", cookie)
    return client.post(
        f"/isolated/{profile}/{document}",
        headers={"origin": origin, "x-csrf-token": csrf},
    )


def test_session_cookie_csrf_ownership_success(client_context: Any) -> None:
    client, session, source, _ = client_context
    result = send(client)
    assert result.status_code == 200
    assert result.json()["rewrites"][0]["section_id"] == "s1"
    assert session.queries == 2 and source.read_count == 1


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "invalid",
        "expired",
        "revoked",
        "csrf",
        "origin",
        "foreign",
        "wrong_profile",
        "not_found",
        "failed",
    ],
)
def test_denials_precede_fictional_read(client_context: Any, case: str) -> None:
    client, session, source, _ = client_context
    options: dict[str, Any] = {}
    if case == "missing":
        options["cookie"] = None
    if case == "invalid":
        options["cookie"] = "invalid"
    if case == "expired":
        session.auth_session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    if case == "revoked":
        session.auth_session.revoked_at = datetime.now(UTC)
    if case == "csrf":
        options["csrf"] = "wrong"
    if case == "origin":
        options["origin"] = "http://example.invalid"
    if case == "foreign":
        session.user.id = OTHER
        session.auth_session.user_id = OTHER
    if case == "wrong_profile":
        options["profile"] = OTHER_PROFILE
    if case == "not_found":
        options["document"] = uuid.UUID(int=99)
    if case == "failed":
        session.status = ParsingStatus.FAILED
    result = send(client, **options)
    assert result.status_code in {401, 403, 404}
    assert source.read_count == 0


def test_real_session_and_ownership_to_simulated_extracted_read(client_context: Any) -> None:
    client, session, _, storage = client_context
    client.cookies.set("vaganexo_session", TOKEN)
    response = client.post(
        f"/isolated-read/{PROFILE}/{DOCUMENT}",
        headers={"origin": "http://localhost:3000", "x-csrf-token": CSRF},
    )
    assert response.status_code == 200
    assert response.json()["rewrites"][0]["excerpt"] == "Python"
    assert storage.read_count == 0 and session.closed


@pytest.mark.parametrize("case", ["foreign", "wrong_profile", "missing_extraction"])
def test_authorized_read_denials_do_not_read_storage(client_context: Any, case: str) -> None:
    client, session, _, storage = client_context
    client.cookies.set("vaganexo_session", TOKEN)
    profile = PROFILE
    if case == "foreign":
        session.user.id = OTHER
        session.auth_session.user_id = OTHER
    if case == "wrong_profile":
        profile = OTHER_PROFILE
    if case == "missing_extraction":
        session.extraction_present = False
    response = client.post(
        f"/isolated-read/{profile}/{DOCUMENT}",
        headers={"origin": "http://localhost:3000", "x-csrf-token": CSRF},
    )
    assert response.status_code == 404
    assert storage.read_count == 0


def test_authoritative_size_limit(client_context: Any) -> None:
    client, session, _, storage = client_context
    client.cookies.set("vaganexo_session", TOKEN)
    session.extracted_text = "x" * 20_001
    response = client.post(
        f"/isolated-read/{PROFILE}/{DOCUMENT}",
        headers={"origin": "http://localhost:3000", "x-csrf-token": CSRF},
    )
    assert response.status_code == 422
    assert session.closed and storage.read_count == 0


@pytest.mark.parametrize("key", [None, "foreign/path.txt"])
def test_missing_or_divergent_mirror_does_not_override_authoritative_text(
    client_context: Any, key: Any
) -> None:
    client, session, _, storage = client_context
    client.cookies.set("vaganexo_session", TOKEN)
    session.extracted_key = key
    storage.content = b"different untrusted mirror"
    response = client.post(
        f"/isolated-read/{PROFILE}/{DOCUMENT}",
        headers={"origin": "http://localhost:3000", "x-csrf-token": CSRF},
    )
    assert response.status_code == 200
    assert response.json()["original_sections"][0]["text"] == session.extracted_text
    assert storage.read_count == 0
