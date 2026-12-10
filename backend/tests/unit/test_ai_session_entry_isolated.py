"""Test-only ASGI entry using real auth/session logic and a synthetic query collaborator."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Annotated, Any, cast

import pytest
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

TOKEN = "synthetic-session-token"
CSRF = "synthetic-csrf-token"
PERSISTED_RESUME_SENTINEL = "PERSISTED_USER_RESUME_SENTINEL_NOT_FOR_PROVIDER"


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
        self.extraction_queries = 0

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
            self.extraction_queries += 1
            return SimpleNamespace(extracted_text=PERSISTED_RESUME_SENTINEL)
        return super().scalar(statement)


@pytest.fixture
def client_context() -> Any:
    import json

    session = SessionRows()
    source = FictionalSource()
    settings = Settings.model_construct()
    auth = AuthService(session, settings=settings, rate_limiter=InMemoryRateLimiter())  # type: ignore[arg-type]
    output = {
        "rewrites": [
            {
                "source_span_id": "span_0",
                "requirement_index": 0,
            }
        ],
        "gaps": [],
    }
    provider_inputs: list[str] = []

    def fake_response(request: Any) -> str:
        provider_inputs.append(request.text)
        return json.dumps(output)

    provider = build_text_service(ProviderConfig("fake", "test"), fake_response=fake_response)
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
            intelligence=ResumeIntelligence(provider),
        )
        return result.model_dump()

    with TestClient(app) as client:
        yield client, session, source, provider_inputs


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
    client, session, source, provider_inputs = client_context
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
    assert session.extraction_queries == 0 and not provider_inputs


def test_persisted_resume_sentinel_never_reaches_provider(client_context: Any) -> None:
    client, session, source, provider_inputs = client_context
    client.cookies.set("vaganexo_session", TOKEN)
    response = client.post(
        f"/isolated-read/{PROFILE}/{DOCUMENT}",
        headers={"origin": "http://localhost:3000", "x-csrf-token": CSRF},
    )
    assert response.status_code == 200
    assert response.json()["rewrites"][0]["excerpt"] == "Criei relatórios em Python."
    assert session.closed and source.read_count == 0
    assert session.extraction_queries == 0
    assert len(provider_inputs) == 1
    payload = json.loads(provider_inputs[0].split("RESUME_DATA=", 1)[1])
    assert payload["source_spans"][0]["text"] == "Criei relatórios em Python."
    assert PERSISTED_RESUME_SENTINEL not in provider_inputs[0]


def test_synthetic_entry_does_not_accept_caller_supplied_source() -> None:
    session = SessionRows()
    provider_inputs: list[str] = []

    def fake_response(request: Any) -> str:
        provider_inputs.append(request.text)
        return "{}"

    with pytest.raises(TypeError, match="unexpected keyword argument 'source'"):
        isolated_resume_suggestions(
            actor=session.user,
            profile_id=PROFILE,
            document_id=DOCUMENT,
            session_factory=lambda: cast(Session, session),
            source=FictionalSource(),  # type: ignore[call-arg]
            intelligence=ResumeIntelligence(
                build_text_service(ProviderConfig("fake", "test"), fake_response=fake_response)
            ),
        )

    assert session.queries == 0
    assert session.extraction_queries == 0
    assert not provider_inputs


@pytest.mark.parametrize("case", ["foreign", "wrong_profile"])
def test_authorized_read_denials_do_not_read_fixture_or_extraction(
    client_context: Any, case: str
) -> None:
    client, session, source, provider_inputs = client_context
    client.cookies.set("vaganexo_session", TOKEN)
    profile = PROFILE
    if case == "foreign":
        session.user.id = OTHER
        session.auth_session.user_id = OTHER
    if case == "wrong_profile":
        profile = OTHER_PROFILE
    response = client.post(
        f"/isolated-read/{profile}/{DOCUMENT}",
        headers={"origin": "http://localhost:3000", "x-csrf-token": CSRF},
    )
    assert response.status_code == 404
    assert session.extraction_queries == 0
    assert session.closed and source.read_count == 0 and not provider_inputs
