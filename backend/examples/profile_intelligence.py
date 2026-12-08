"""Fictional local-only demonstration through Settings and the fake provider."""

import asyncio
import json

from pydantic import SecretStr

from app.ai.composition import text_service_from_settings
from app.ai.profile_intelligence import ProfileIntelligence
from app.core.config import Settings


async def main() -> None:
    settings = Settings.model_construct(
        ai_provider="fake", ai_model="fake-v1", ai_api_key=SecretStr("")
    )
    fake_output = json.dumps({"summary": "Profissional fictício de dados.", "skills": ["Python"]})
    service = text_service_from_settings(settings, fake_response=fake_output)
    result = await ProfileIntelligence(service).summarize(
        {"role": "Analista de dados fictício", "skills": ["Python"]}
    )
    print(result.model_dump_json())


if __name__ == "__main__":
    asyncio.run(main())
