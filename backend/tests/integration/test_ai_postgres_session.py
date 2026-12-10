"""Synthetic ASGI composition with separate, bounded PostgreSQL sessions."""

import json
from collections.abc import Iterator
from typing import Annotated, Any
from uuid import UUID

from examples.resume_flow import RESUME_OUTPUT
from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session

from app.ai.fake import FakeTextProvider
from app.ai.isolated_resume_entry import isolated_resume_suggestions
from app.ai.provider import TextRequest, TextResponse
from app.ai.resume_intelligence import ResumeIntelligence
from app.ai.service import ProviderConfig, TextGenerationService
from app.auth.dependencies import get_rate_limiter, require_csrf_user
from app.auth.rate_limit import InMemoryRateLimiter
from app.auth.service import AuthService
from app.database.dependencies import get_db
from app.main import create_app
from app.models.candidate_profile import CandidateProfile
from app.models.enums import ParsingStatus
from app.models.resume_document import ResumeDocument
from app.models.resume_extraction import ResumeExtraction
from app.models.user import User
from app.profile.exceptions import ProfileEngineError

PERSISTED_RESUME_SENTINEL = "PERSISTED_USER_RESUME_SENTINEL_NOT_FOR_PROVIDER"


def test_synthetic_ai_session_and_ownership(db_session: Session, test_engine: Engine) -> None:
    auth = AuthService(db_session, rate_limiter=InMemoryRateLimiter())
    owner = auth.create_user(email="ai-owner@example.com", password="FictionalPassword123!")
    auth.create_user(email="ai-other@example.com", password="FictionalPassword123!")
    profile = CandidateProfile(user_id=owner.id, full_name="Pessoa fictícia")
    db_session.add(profile)
    db_session.flush()
    document = ResumeDocument(
        candidate_profile_id=profile.id,
        original_filename="fictional.pdf",
        media_type="application/pdf",
        file_size=1,
        sha256_hash="a" * 64,
        storage_key="fictional/file.pdf",
        parsing_status=ParsingStatus.COMPLETED,
    )
    db_session.add(document)
    db_session.flush()
    db_session.add(
        ResumeExtraction(
            resume_document_id=document.id,
            extracted_text=PERSISTED_RESUME_SENTINEL,
            parser_name="fictional",
            parser_version="1",
        )
    )
    db_session.commit()
    profile_id, document_id = profile.id, document.id
    auth_sessions: list[Session] = []
    read_sessions: list[Session] = []
    extraction_queries: list[str] = []
    calls: list[tuple[bool, bool]] = []
    provider_inputs: list[str] = []

    def sessions() -> Iterator[Session]:
        with Session(test_engine, expire_on_commit=False) as session:
            auth_sessions.append(session)
            yield session

    def reading() -> Session:
        session = Session(test_engine, expire_on_commit=False)
        read_sessions.append(session)
        return session

    def detached_actor(
        actor: Annotated[User, Depends(require_csrf_user)],
        session: Annotated[Session, Depends(get_db)],
    ) -> User:
        session.expunge(actor)
        session.rollback()
        return actor

    class ObservedProvider(FakeTextProvider):
        async def generate(self, request: TextRequest) -> TextResponse:
            calls.append((auth_sessions[-1].in_transaction(), read_sessions[-1].in_transaction()))
            provider_inputs.append(request.text)
            return await super().generate(request)

    app = create_app()
    app.dependency_overrides[get_db] = sessions
    app.dependency_overrides[get_rate_limiter] = lambda: InMemoryRateLimiter()
    provider = ObservedProvider("fake", response_text=json.dumps(RESUME_OUTPUT))
    intelligence = ResumeIntelligence(
        TextGenerationService(ProviderConfig("fake", "fake"), provider)
    )

    @app.exception_handler(ProfileEngineError)
    async def profile_error(_: Request, error: ProfileEngineError) -> JSONResponse:
        return JSONResponse({"detail": error.detail}, status_code=error.status_code)

    @app.post("/synthetic-ai/{profile_id}/{document_id}")
    async def endpoint(
        profile_id: UUID, document_id: UUID, actor: Annotated[User, Depends(detached_actor)]
    ) -> Any:
        result = await isolated_resume_suggestions(
            actor=actor,
            profile_id=profile_id,
            document_id=document_id,
            session_factory=reading,
            intelligence=intelligence,
        )
        return result.model_dump()

    def observe(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        if "resume_extractions" in statement.casefold():
            extraction_queries.append(statement)

    event.listen(test_engine, "before_cursor_execute", observe)
    try:
        with TestClient(app) as client:
            path = f"/synthetic-ai/{profile_id}/{document_id}"
            for email in ("ai-other@example.com", "ai-owner@example.com"):
                login = client.post(
                    "/api/v1/auth/login", json={"email": email, "password": "FictionalPassword123!"}
                )
                assert login.status_code == 200
                response = client.post(path, headers={"X-CSRF-Token": login.json()["csrf_token"]})
                if email.startswith("ai-other"):
                    assert response.status_code == 404
                    assert not extraction_queries and not calls and not provider_inputs
                else:
                    assert response.status_code == 200
                    assert (
                        response.json()["original_sections"][0]["text"]
                        == "Criei relatórios em Python."
                    )
                    assert not extraction_queries
                    assert calls == [(False, False)]
                    assert len(provider_inputs) == 1
                    payload = json.loads(provider_inputs[0].split("RESUME_DATA=", 1)[1])
                    assert payload["source_spans"][0]["text"] == "Criei relatórios em Python."
                    assert PERSISTED_RESUME_SENTINEL not in provider_inputs[0]
    finally:
        event.remove(test_engine, "before_cursor_execute", observe)
