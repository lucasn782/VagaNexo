"""Fixed in-memory SQL collaborator for the synthetic-only example and tests."""

import uuid
from typing import Any

from app.models.candidate_profile import CandidateProfile
from app.models.enums import ParsingStatus
from app.models.resume_document import ResumeDocument

OWNER = uuid.UUID(int=1)
OTHER = uuid.UUID(int=2)
PROFILE = uuid.UUID(int=11)
OTHER_PROFILE = uuid.UUID(int=12)
DOCUMENT = uuid.UUID(int=21)


class FixtureSession:
    """Evaluates expected ownership queries against fixed fictional rows, never a database."""

    def __init__(self, status: ParsingStatus = ParsingStatus.COMPLETED) -> None:
        self.status = status
        self.queries = 0

    def scalar(self, statement: Any) -> Any:
        self.queries += 1
        params = statement.compile().params
        entity = statement.column_descriptions[0]["entity"]
        if entity is CandidateProfile:
            if set(params) != {"id_1", "user_id_1"}:
                raise AssertionError("unexpected profile query")
            if params["id_1"] in {PROFILE, OTHER_PROFILE} and params["user_id_1"] == OWNER:
                return params["id_1"]
            return None
        if entity is ResumeDocument:
            if set(params) != {"id_1", "candidate_profile_id_1"}:
                raise AssertionError("unexpected document query")
            if params["id_1"] == DOCUMENT and params["candidate_profile_id_1"] == PROFILE:
                return ResumeDocument(
                    id=DOCUMENT, candidate_profile_id=PROFILE, parsing_status=self.status
                )
            return None
        raise AssertionError("unexpected query")
