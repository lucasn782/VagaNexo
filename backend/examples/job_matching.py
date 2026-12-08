"""End-to-end fictional profile, job extraction and deterministic comparison."""

import asyncio
import json

from app.ai.job_intelligence import JobIntelligence
from app.ai.profile_intelligence import ProfileIntelligence
from app.ai.service import ProviderConfig, build_text_service
from app.matching.deterministic import match_profile_to_job


async def main() -> None:
    profile = {"role": "Analista fictício", "skills": ["Python", "SQL"]}
    job = {"title": "Vaga fictícia", "description": "Python obrigatório. JavaScript desejável."}
    profile_service = build_text_service(
        ProviderConfig("fake", "fake-v1"),
        fake_response=json.dumps({"summary": "Resumo sugerido.", "skills": ["Python"]}),
    )
    job_service = build_text_service(
        ProviderConfig("fake", "fake-v1"),
        fake_response=json.dumps(
            {
                "requirements": [
                    {
                        "skill": "python",
                        "classification": "required",
                        "evidence": "Python obrigatório",
                    },
                    {
                        "skill": "JavaScript",
                        "classification": "preferred",
                        "evidence": "JavaScript desejável",
                    },
                ]
            }
        ),
    )
    summary = await ProfileIntelligence(profile_service).summarize(profile)
    requirements = await JobIntelligence(job_service).extract(job)
    result = match_profile_to_job(profile, requirements)
    print(
        json.dumps(
            {
                "profile_suggestion": summary.model_dump(),
                "matches": [
                    {
                        **item.requirement.model_dump(),
                        "status": item.status,
                        "classification_conflict": item.classification_conflict,
                    }
                    for item in (*result.required, *result.preferred, *result.unspecified)
                ],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
