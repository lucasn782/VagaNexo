"""Unregistered synthetic-only entry using real auth and ownership checks.

The source is a closed fictional fixture. Persisted resume extractions are never read.
This module does not register a production route or authorize real data transmission.
"""

import uuid
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.ai.resume_intelligence import ResumeIntelligence, ResumeSuggestions
from app.ai.synthetic_authorized_resume import FictionalSource
from app.auth.dependencies import get_current_active_user
from app.models.enums import ParsingStatus
from app.models.user import User
from app.profile.exceptions import RecordNotFoundError
from app.profile.service import ProfileService


async def isolated_resume_suggestions(
    *,
    actor: User,
    profile_id: uuid.UUID,
    document_id: uuid.UUID,
    session_factory: Callable[[], Session],
    intelligence: ResumeIntelligence,
) -> ResumeSuggestions:
    """Check document access, then send only the module's closed fixture to intelligence."""
    actor = get_current_active_user(actor)
    with session_factory() as session:
        profiles = ProfileService(session, user_id=actor.id)
        document = profiles.get_resume_document(profile_id, document_id)
        if document.parsing_status not in {
            ParsingStatus.COMPLETED,
            ParsingStatus.COMPLETED_WITH_WARNINGS,
        }:
            raise RecordNotFoundError("record not found for this profile")
    resume, job, requirements, profile = FictionalSource().read()
    return await intelligence.suggest(resume, job, requirements, profile)
