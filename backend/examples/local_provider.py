"""Shared provider composition for explicitly requested local examples."""

import argparse
from collections.abc import Callable
from dataclasses import replace

import httpx

from app.ai.composition import provider_config_from_settings
from app.ai.openai_compatible import (
    MAX_GENERATION_TOKENS,
    MAX_HTTP_REQUEST_BYTES,
    MAX_HTTP_RESPONSE_BYTES,
    OpenAICompatibleProvider,
    validate_local_base_url,
)
from app.ai.provider import (
    InvalidConfigurationError,
    TextProvider,
    TextRequest,
    TextResponse,
)
from app.ai.service import ProviderConfig, TextGenerationService
from app.core.config import Settings

MIN_LOCAL_EXAMPLE_TIMEOUT_SECONDS = 0.1
MAX_LOCAL_EXAMPLE_TIMEOUT_SECONDS = 300.0


def bounded_local_timeout(value: str) -> float:
    try:
        timeout = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("timeout must be between 0.1 and 300 seconds") from None
    if not 0.1 <= timeout <= MAX_LOCAL_EXAMPLE_TIMEOUT_SECONDS:
        raise argparse.ArgumentTypeError("timeout must be between 0.1 and 300 seconds")
    return timeout


def bounded_local_max_tokens(value: str) -> int:
    try:
        max_tokens = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "max tokens must be an integer between 1 and 4096"
        ) from None
    if not 1 <= max_tokens <= MAX_GENERATION_TOKENS:
        raise argparse.ArgumentTypeError("max tokens must be an integer between 1 and 4096")
    return max_tokens


def add_native_smoke_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--disable-thinking",
        action="store_true",
        help="use LM Studio's native chat API with reasoning disabled",
    )
    parser.add_argument(
        "--max-tokens",
        type=bounded_local_max_tokens,
        help="bounded output-token limit; required with --disable-thinking",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=bounded_local_timeout,
        help="bounded timeout; required with --disable-thinking",
    )


def require_native_smoke_limits(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if args.disable_thinking and (args.max_tokens is None or args.timeout_seconds is None):
        parser.error("--disable-thinking requires --max-tokens and --timeout-seconds")


class _NativeLMStudioChatProvider:
    """Example-only client for LM Studio's native chat endpoint."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None,
        max_output_tokens: int,
        transport_factory: Callable[[], httpx.AsyncBaseTransport] | None,
    ) -> None:
        if (
            type(max_output_tokens) is not int
            or not 1 <= max_output_tokens <= MAX_GENERATION_TOKENS
        ):
            raise InvalidConfigurationError("Local example options are outside the allowed range")
        completions_url = validate_local_base_url(base_url)
        origin = completions_url.removesuffix("/v1/chat/completions")
        self._url = f"{origin}/api/v1/chat"
        self._model = model
        self._api_key = api_key
        self._max_output_tokens = max_output_tokens
        self._transport_factory = transport_factory

    async def generate(self, request: TextRequest) -> TextResponse:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            payload = httpx.Request(
                "POST",
                self._url,
                json={
                    "model": self._model,
                    "input": request.text,
                    "reasoning": "off",
                    "max_output_tokens": self._max_output_tokens,
                    "store": False,
                    "stream": False,
                },
            ).content
        except (TypeError, ValueError):
            raise ValueError("invalid native chat request") from None
        if len(payload) > MAX_HTTP_REQUEST_BYTES:
            raise ValueError("native chat request exceeds limit")
        headers["Content-Type"] = "application/json"
        headers["Accept-Encoding"] = "identity"
        transport = None if self._transport_factory is None else self._transport_factory()
        async with (
            httpx.AsyncClient(
                transport=transport,
                follow_redirects=False,
                trust_env=False,
                timeout=None,
            ) as client,
            client.stream("POST", self._url, headers=headers, content=payload) as response,
        ):
            response.raise_for_status()
            encoding = response.headers.get("content-encoding", "identity").strip().lower()
            if encoding != "identity":
                raise ValueError("unsupported native chat content encoding")
            length = response.headers.get("content-length")
            if length is not None:
                if not length.isascii() or not length.isdecimal() or len(length) > 12:
                    raise ValueError("invalid native chat content length")
                if int(length) > MAX_HTTP_RESPONSE_BYTES:
                    raise ValueError("native chat response exceeds limit")
            body = bytearray()
            async for chunk in response.aiter_raw(chunk_size=65_536):
                if len(body) + len(chunk) > MAX_HTTP_RESPONSE_BYTES:
                    raise ValueError("native chat response exceeds limit")
                body.extend(chunk)
        result = httpx.Response(200, content=bytes(body)).json()
        if not isinstance(result, dict) or not isinstance(result.get("output"), list):
            raise ValueError("invalid native chat response")
        messages = [
            item.get("content")
            for item in result["output"]
            if isinstance(item, dict) and item.get("type") == "message"
        ]
        text = next(
            (content for content in messages if isinstance(content, str) and content.strip()),
            None,
        )
        if text is None:
            raise ValueError("invalid native chat response")
        model = result.get("model_instance_id", self._model)
        if not isinstance(model, str) or not model.strip():
            raise ValueError("invalid native chat response")
        return TextResponse(text=text, model=model)


def build_local_text_service(
    *,
    base_url: str,
    model: str,
    timeout_seconds: float = 5.0,
    max_tokens: int | None = None,
    disable_thinking: bool = False,
    transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
) -> TextGenerationService:
    """Build a local-only service from explicit arguments and process AI_API_KEY.

    `_env_file=None` prevents examples from loading secrets from a `.env` file.
    """
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not MIN_LOCAL_EXAMPLE_TIMEOUT_SECONDS
        <= timeout_seconds
        <= MAX_LOCAL_EXAMPLE_TIMEOUT_SECONDS
        or (
            max_tokens is not None
            and (type(max_tokens) is not int or not 1 <= max_tokens <= MAX_GENERATION_TOKENS)
        )
    ):
        raise InvalidConfigurationError("Local example options are outside the allowed range")
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]  # Supported by Pydantic Settings at runtime.
        ai_provider="openai-compatible",
        ai_base_url=base_url,
        ai_model=model,
    )
    config: ProviderConfig = replace(
        provider_config_from_settings(settings), timeout_seconds=timeout_seconds
    )
    if type(disable_thinking) is not bool:
        raise InvalidConfigurationError("Local example options are outside the allowed range")
    if disable_thinking:
        if max_tokens is None:
            raise InvalidConfigurationError("Local example options are outside the allowed range")
        provider: TextProvider = _NativeLMStudioChatProvider(
            base_url=config.base_url or "",
            model=config.model,
            api_key=config.api_key,
            max_output_tokens=max_tokens,
            transport_factory=transport_factory,
        )
    else:
        provider = OpenAICompatibleProvider(
            base_url=config.base_url,
            model=config.model,
            api_key=config.api_key,
            max_tokens=max_tokens,
            transport_factory=transport_factory,
        )
    return TextGenerationService(config, provider)
