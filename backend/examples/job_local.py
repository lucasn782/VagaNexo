"""Fictional structured extraction via mock transport or an explicitly requested local server."""

import argparse
import asyncio
import json
from collections.abc import Callable

import httpx
from examples.local_provider import (
    add_native_smoke_arguments,
    build_local_text_service,
    require_native_smoke_limits,
)
from examples.mock_http import StreamingMockTransport

from app.ai.job_intelligence import JobIntelligence


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True)
    add_native_smoke_arguments(parser)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true")
    mode.add_argument("--run-local", action="store_true")
    return parser


async def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    require_native_smoke_limits(parser, args)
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
            if args.disable_thinking:
                response = {
                    "model_instance_id": "synthetic-model-instance",
                    "output": [{"type": "message", "content": json.dumps(payload)}],
                }
            else:
                response = {"choices": [{"message": {"content": json.dumps(payload)}}]}
            return StreamingMockTransport(lambda _: httpx.Response(200, json=response))

        factory = create_transport
    service = build_local_text_service(
        base_url=args.base_url,
        model=args.model,
        timeout_seconds=args.timeout_seconds or 5.0,
        max_tokens=args.max_tokens,
        disable_thinking=args.disable_thinking,
        transport_factory=factory,
    )
    result = await JobIntelligence(service).extract(
        {"title": "Vaga fictícia", "description": "Python obrigatório."}
    )
    print(result.model_dump_json())


if __name__ == "__main__":
    asyncio.run(main())
