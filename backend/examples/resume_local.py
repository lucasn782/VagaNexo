"""Explicit local smoke entry; never starts or discovers an LM Studio server."""

import argparse
import asyncio

from examples.resume_flow import JOB, JOB_OUTPUT, PROFILE, RESUME

from app.ai.resume_intelligence import ResumeIntelligence
from app.ai.service import ProviderConfig, build_text_service


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--run-local", action="store_true", required=True)
    args = parser.parse_args()
    provider = build_text_service(
        ProviderConfig("openai-compatible", args.model, base_url=args.base_url)
    )
    output = await ResumeIntelligence(provider).suggest(RESUME, JOB, JOB_OUTPUT, PROFILE)
    print(output.model_dump_json())


if __name__ == "__main__":
    asyncio.run(main())
