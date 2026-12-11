"""Synthetic-only integration of existing active-user and ownership checks.

The caller must supply a user obtained from the existing authenticated dependency.
This internal fixture-only entry point does not authenticate a request or session itself.
"""

import uuid
from typing import Any, cast

from sqlalchemy.orm import Session

from app.ai.resume_intelligence import ResumeIntelligence, ResumeSuggestions
from app.auth.dependencies import get_current_active_user
from app.auth.exceptions import AuthenticationRequiredError
from app.models.enums import ParsingStatus
from app.models.user import User
from app.profile.exceptions import RecordNotFoundError
from app.profile.service import ProfileService


class FictionalSource:
    """Closed fictional payload; this class never reads a document or a filesystem."""

    def __init__(self) -> None:
        self.read_count = 0

    def read(self) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        self.read_count += 1
        return (
            {"sections": [{"section_id": "s1", "text": "Criei relatórios em Python."}]},
            {"title": "Vaga fictícia", "description": "Python obrigatório. SQL desejável."},
            {
                "requirements": [
                    {
                        "skill": "Python",
                        "classification": "required",
                        "evidence": "Python obrigatório",
                    },
                    {"skill": "SQL", "classification": "preferred", "evidence": "SQL desejável"},
                ]
            },
            {"role": "Analista fictício", "skills": ["Python"]},
        )


class SyntheticAuthorizedResume:
    """Fixture-only service; no route, actual resume source, or production policy."""

    def __init__(
        self,
        *,
        session: object,
        source: FictionalSource,
        intelligence: ResumeIntelligence,
        policy: str,
    ) -> None:
        if (
            policy != "synthetic-only"
            or type(source) is not FictionalSource
            or isinstance(session, Session)
        ):
            raise ValueError("synthetic policy required")
        self._session = cast(Session, session)
        self._source = source
        self._intelligence = intelligence

    async def suggest(
        self, actor: User | None, profile_id: uuid.UUID, document_id: uuid.UUID
    ) -> ResumeSuggestions:
        if not isinstance(actor, User) or not isinstance(actor.id, uuid.UUID):
            raise AuthenticationRequiredError()
        get_current_active_user(actor)
        if not isinstance(profile_id, uuid.UUID) or not isinstance(document_id, uuid.UUID):
            raise RecordNotFoundError("record not found for this profile")
        profiles = ProfileService(self._session, user_id=actor.id)
        document = profiles.get_resume_document(profile_id, document_id)
        if document.parsing_status not in {
            ParsingStatus.COMPLETED,
            ParsingStatus.COMPLETED_WITH_WARNINGS,
        }:
            raise RecordNotFoundError("record not found for this profile")
        resume, job, requirements, profile = self._source.read()
        return await self._intelligence.suggest(resume, job, requirements, profile)
