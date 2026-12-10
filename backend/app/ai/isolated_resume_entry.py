"""Unregistered integration primitive for an explicitly composed test application.

The caller supplies the user from real auth dependencies and a dedicated session factory.
This module does not register a production route or authorize real data transmission.
"""

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.ai.resume_intelligence import (
    InvalidResumeInputError,
    ResumeIntelligence,
    ResumeSuggestions,
)
from app.auth.dependencies import get_current_active_user
from app.models.enums import ParsingStatus
from app.models.user import User
from app.profile.exceptions import RecordNotFoundError
from app.profile.service import ProfileService
from app.resume_import.service import ResumeImportService
from app.resume_import.storage import ResumeStorage

MAX_EXTRACTED_BYTES = 20_000


async def isolated_resume_suggestions(
    *,
    actor: User,
    profile_id: uuid.UUID,
    document_id: uuid.UUID,
    session_factory: Callable[[], Session],
    storage: ResumeStorage,
    intelligence: ResumeIntelligence,
    policy: str,
    job: Any,
    requirements: Any,
) -> ResumeSuggestions:
    """Read one authorized extracted artifact; the session closes before provider execution."""
    if policy != "synthetic-only":
        raise ValueError("synthetic policy required")
    actor = get_current_active_user(actor)
    with session_factory() as session:
        profiles = ProfileService(session, user_id=actor.id)
        document = profiles.get_resume_document(profile_id, document_id)
        if document.parsing_status not in {
            ParsingStatus.COMPLETED,
            ParsingStatus.COMPLETED_WITH_WARNINGS,
        }:
            raise RecordNotFoundError("record not found for this profile")
        profile = profiles.get_profile(profile_id)
        extraction = ResumeImportService(session, storage, user_id=actor.id).get_extraction(
            profile_id, document_id
        )
        try:
            text = extraction.extracted_text
            raw = text.encode("utf-8")
            if len(raw) > MAX_EXTRACTED_BYTES:
                raise InvalidResumeInputError("Resume input is invalid")
        except (AttributeError, UnicodeEncodeError):
            raise InvalidResumeInputError("Resume input is invalid") from None
        payload = {
            "role": profile.professional_headline or "Não informado",
            "skills": [item.name for item in profile.skills],
        }
    return await intelligence.suggest(
        {"sections": [{"section_id": "s1", "text": text}]}, job, requirements, payload
    )
