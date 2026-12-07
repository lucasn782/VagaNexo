"""Fictional structured extraction via mock transport or an explicitly requested local server."""

import argparse
import asyncio
import json
from collections.abc import Callable

import httpx
from examples.mock_http import StreamingMockTransport

from app.ai.job_intelligence import JobIntelligence
from app.ai.service import ProviderConfig, build_text_service


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true")
    mode.add_argument("--run-local", action="store_true")
    args = parser.parse_args()
    factory: Callable[[], httpx.AsyncBaseTransport] | None = None
    if args.mock:

        def create_transport() -> httpx.AsyncBaseTransport:
            payload = {
                "requirements": [
                    {
                        "skill": "Python",
                        "classification": "required",
                        "evidence": "Python obrigatório",
                    }
                ]
            }
            return StreamingMockTransport(
                lambda _: httpx.Response(
                    200, json={"choices": [{"message": {"content": json.dumps(payload)}}]}
                )
            )

        factory = create_transport
    service = build_text_service(
        ProviderConfig("openai-compatible", args.model, base_url=args.base_url),
        transport_factory=factory,
    )
    result = await JobIntelligence(service).extract(
        {"title": "Vaga fictícia", "description": "Python obrigatório."}
    )
    print(result.model_dump_json())


if __name__ == "__main__":
    asyncio.run(main())
