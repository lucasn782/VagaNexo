"""Demonstrate fictional authorization and denial without a database or network."""

import asyncio
import json
from typing import cast

from examples.resume_flow import RESUME_OUTPUT
from examples.synthetic_access import DOCUMENT, OTHER, OWNER, PROFILE, FixtureSession
from sqlalchemy.orm import Session

from app.ai.resume_intelligence import ResumeIntelligence
from app.ai.service import ProviderConfig, build_text_service
from app.ai.synthetic_authorized_resume import FictionalSource, SyntheticAuthorizedResume
from app.models.user import User
from app.profile.exceptions import ProfileNotFoundError


async def main() -> None:
    source = FictionalSource()
    provider = build_text_service(
        ProviderConfig("fake", "fake-v1"), fake_response=json.dumps(RESUME_OUTPUT)
    )
    flow = SyntheticAuthorizedResume(
        session=cast(Session, FixtureSession()),
        source=source,
        intelligence=ResumeIntelligence(provider),
        policy="synthetic-only",
    )
    actor = User(id=OWNER, status="active", is_active=True)
    result = await flow.suggest(actor, PROFILE, DOCUMENT)
    print("Autorizado:", result.model_dump_json())
    try:
        await flow.suggest(User(id=OTHER, status="active", is_active=True), PROFILE, DOCUMENT)
    except ProfileNotFoundError:
        print("Negado: recurso indisponível")


if __name__ == "__main__":
    asyncio.run(main())
