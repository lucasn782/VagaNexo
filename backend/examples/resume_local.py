"""Explicit local smoke entry; never starts or discovers an LM Studio server."""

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
from examples.resume_flow import JOB, JOB_OUTPUT, PROFILE, RESUME, RESUME_OUTPUT

from app.ai.resume_intelligence import ResumeIntelligence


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
        response_text = json.dumps(RESUME_OUTPUT)

        def create_transport() -> httpx.AsyncBaseTransport:
            if args.disable_thinking:
                response = {
                    "model_instance_id": "synthetic-model-instance",
                    "output": [{"type": "message", "content": response_text}],
                }
            else:
                response = {"choices": [{"message": {"content": response_text}}]}
            return StreamingMockTransport(lambda _: httpx.Response(200, json=response))

        factory = create_transport
    provider = build_local_text_service(
        base_url=args.base_url,
        model=args.model,
        timeout_seconds=args.timeout_seconds or 5.0,
        max_tokens=args.max_tokens,
        disable_thinking=args.disable_thinking,
        transport_factory=factory,
    )
    output = await ResumeIntelligence(provider).suggest(RESUME, JOB, JOB_OUTPUT, PROFILE)
    print(output.model_dump_json())


if __name__ == "__main__":
    asyncio.run(main())
