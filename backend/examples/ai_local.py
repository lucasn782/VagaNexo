"""Fictional prompt for a simulated transport or an explicitly requested local smoke test."""

import argparse
import asyncio
from collections.abc import Callable

import httpx
from examples.mock_http import StreamingMockTransport

from app.ai.provider import TextRequest
from app.ai.service import ProviderConfig, build_text_service


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true")
    mode.add_argument("--run-local", action="store_true")
    args = parser.parse_args()
    transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None
    if args.mock:

        def mock_transport() -> httpx.AsyncBaseTransport:
            return StreamingMockTransport(
                lambda _: httpx.Response(
                    200, json={"choices": [{"message": {"content": "Resposta local fictícia."}}]}
                )
            )

        transport_factory = mock_transport
    service = build_text_service(
        ProviderConfig("openai-compatible", args.model, base_url=args.base_url),
        transport_factory=transport_factory,
    )
    result = await service.generate(TextRequest("Responda com uma saudação fictícia."))
    print(result.text)
    print(f"Modelo informado: {result.model}")


if __name__ == "__main__":
    asyncio.run(main())
