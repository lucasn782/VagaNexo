"""Fictional prompt for a simulated transport or an explicitly requested local smoke test."""

import argparse
import asyncio
from collections.abc import Callable

import httpx
from examples.local_provider import build_local_text_service
from examples.mock_http import StreamingMockTransport

from app.ai.provider import TextRequest

DEFAULT_LOCAL_TIMEOUT_SECONDS = 60.0
MAX_LOCAL_TIMEOUT_SECONDS = 300.0
DEFAULT_LOCAL_MAX_TOKENS = 64
MAX_LOCAL_MAX_TOKENS = 4096


def bounded_timeout(value: str) -> float:
    try:
        timeout = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "timeout must be a number between 0.1 and 300 seconds"
        ) from None
    if not 0.1 <= timeout <= MAX_LOCAL_TIMEOUT_SECONDS:
        raise argparse.ArgumentTypeError("timeout must be a number between 0.1 and 300 seconds")
    return timeout


def bounded_max_tokens(value: str) -> int:
    try:
        max_tokens = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "max tokens must be an integer between 1 and 4096"
        ) from None
    if not 1 <= max_tokens <= MAX_LOCAL_MAX_TOKENS:
        raise argparse.ArgumentTypeError("max tokens must be an integer between 1 and 4096")
    return max_tokens


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument(
        "--timeout-seconds",
        type=bounded_timeout,
        default=DEFAULT_LOCAL_TIMEOUT_SECONDS,
        help="bounded generation timeout for the local model (default: 60 seconds)",
    )
    parser.add_argument(
        "--max-tokens",
        type=bounded_max_tokens,
        default=DEFAULT_LOCAL_MAX_TOKENS,
        help="maximum tokens requested from the local model (default: 64)",
    )
    parser.add_argument(
        "--disable-thinking",
        action="store_true",
        help="use LM Studio's native chat API with reasoning disabled",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true")
    mode.add_argument("--run-local", action="store_true")
    return parser


async def main() -> None:
    args = build_parser().parse_args()
    transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None
    if args.mock:

        def mock_transport() -> httpx.AsyncBaseTransport:
            return StreamingMockTransport(
                lambda _: httpx.Response(
                    200, json={"choices": [{"message": {"content": "Resposta local fictícia."}}]}
                )
            )

        transport_factory = mock_transport
    service = build_local_text_service(
        base_url=args.base_url,
        model=args.model,
        timeout_seconds=args.timeout_seconds,
        max_tokens=args.max_tokens,
        disable_thinking=args.disable_thinking,
        transport_factory=transport_factory,
    )
    result = await service.generate(
        TextRequest("Responda apenas com uma saudação curta em português, sem explicações.")
    )
    print(result.text)
    print(f"Modelo informado: {result.model}")


if __name__ == "__main__":
    asyncio.run(main())
