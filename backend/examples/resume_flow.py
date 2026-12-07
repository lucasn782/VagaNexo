"""Fictional job, deterministic match and reference-checked resume suggestions."""

import asyncio
import json

from app.ai.job_intelligence import JobIntelligence
from app.ai.resume_intelligence import ResumeIntelligence
from app.ai.service import ProviderConfig, build_text_service
from app.matching.deterministic import match_profile_to_job

JOB = {"title": "Vaga fictícia", "description": "Python obrigatório. SQL desejável."}
PROFILE = {"role": "Analista fictício", "skills": ["Python"]}
RESUME = {"sections": [{"section_id": "s1", "text": "Criei relatórios em Python."}]}
JOB_OUTPUT = {
    "requirements": [
        {"skill": "Python", "classification": "required", "evidence": "Python obrigatório"},
        {"skill": "SQL", "classification": "preferred", "evidence": "SQL desejável"},
    ]
}
RESUME_OUTPUT = {
    "rewrites": [
        {
            "suggestion": "Desenvolvi relatórios usando Python.",
            "section_id": "s1",
            "excerpt": "Criei relatórios em Python",
            "requirement_index": 0,
        }
    ],
    "gaps": [
        {
            "kind": "confirm",
            "message": "Confirme se possui experiência com SQL.",
            "requirement_index": 1,
        }
    ],
}


async def main() -> None:
    config = ProviderConfig("fake", "fake-v1")
    job_service = build_text_service(config, fake_response=json.dumps(JOB_OUTPUT))
    resume_service = build_text_service(config, fake_response=json.dumps(RESUME_OUTPUT))
    requirements = await JobIntelligence(job_service).extract(JOB)
    matching = match_profile_to_job(PROFILE, requirements)
    suggestions = await ResumeIntelligence(resume_service).suggest(
        RESUME, JOB, requirements, PROFILE
    )
    print(
        json.dumps(
            {
                "job_requirements": requirements.model_dump(),
                "matches": [
                    {"requirement": x.requirement.model_dump(), "status": x.status}
                    for x in (*matching.required, *matching.preferred, *matching.unspecified)
                ],
                "resume_suggestions": suggestions.model_dump(),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
