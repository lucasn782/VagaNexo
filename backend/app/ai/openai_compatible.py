"""Local OpenAI-compatible chat completions adapter."""

import ipaddress
import json
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.ai.provider import (
    InvalidConfigurationError,
    InvalidInputError,
    TextRequest,
    TextResponse,
    TokenUsage,
)

MAX_HTTP_REQUEST_BYTES = 1_048_576
MAX_HTTP_RESPONSE_BYTES = 262_144
MAX_GENERATION_TOKENS = 4096


def validate_local_base_url(base_url: str | None) -> str:
    error = "AI provider configuration is invalid or unsupported"
    if not isinstance(base_url, str) or not base_url or any(ord(c) <= 32 for c in base_url):
        raise InvalidConfigurationError(error)
    try:
        parts = urlsplit(base_url)
        host = parts.hostname
        port = parts.port
        if (
            parts.scheme not in {"http", "https"}
            or host is None
            or parts.username is not None
            or parts.password is not None
            or parts.query
            or parts.fragment
            or parts.path.rstrip("/") not in {"", "/v1"}
            or port == 0
        ):
            raise ValueError
        if host == "localhost":
            # Avoid DNS or hosts-file resolution redirecting a local-only request.
            host = "127.0.0.1"
        else:
            address = ipaddress.ip_address(host)
            if not address.is_loopback:
                raise ValueError
            host = f"[{address}]" if address.version == 6 else str(address)
        authority = host if port is None else f"{host}:{port}"
        return f"{parts.scheme}://{authority}/v1/chat/completions"
    except ValueError:
        raise InvalidConfigurationError(error) from None


def _token_count(value: Any) -> int | None:
    if value is None:
        return None
    if type(value) is not int or value < 0:
        raise ValueError("invalid provider response")
    return value


def _normalize(payload: Any) -> TextResponse:
    if not isinstance(payload, dict):
        raise ValueError("invalid provider response")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError("invalid provider response")
    message = choices[0].get("message")
    if not isinstance(message, dict):
        raise ValueError("invalid provider response")
    text = message.get("content")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("invalid provider response")
    model = payload.get("model")
    if model is not None and (not isinstance(model, str) or not model.strip()):
        raise ValueError("invalid provider response")
    usage = payload.get("usage")
    if usage is not None:
        if not isinstance(usage, dict):
            raise ValueError("invalid provider response")
        usage = TokenUsage(
            input_tokens=_token_count(usage.get("prompt_tokens")),
            output_tokens=_token_count(usage.get("completion_tokens")),
        )
    return TextResponse(text=text, model=model, usage=usage)


class OpenAICompatibleProvider:
    def __init__(
        self,
        *,
        base_url: str | None,
        model: str,
        api_key: str | None = None,
        max_tokens: int | None = None,
        transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
    ) -> None:
        if max_tokens is not None and (
            type(max_tokens) is not int or not 1 <= max_tokens <= MAX_GENERATION_TOKENS
        ):
            raise InvalidConfigurationError("AI provider configuration is invalid or unsupported")
        self._url = validate_local_base_url(base_url)
        self._model = model
        self._api_key = api_key
        self._max_tokens = max_tokens
        self._transport_factory = transport_factory

    async def generate(self, request: TextRequest) -> TextResponse:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            request_body: dict[str, Any] = {
                "model": self._model,
                "messages": [{"role": "user", "content": request.text}],
                "stream": False,
            }
            if self._max_tokens is not None:
                request_body["max_tokens"] = self._max_tokens
            payload = json.dumps(
                request_body,
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
        except (UnicodeEncodeError, TypeError, ValueError):
            raise InvalidInputError("Text generation request is invalid") from None
        if len(payload) > MAX_HTTP_REQUEST_BYTES:
            raise InvalidInputError("Text generation request exceeds limit")
        headers["Content-Type"] = "application/json"
        headers["Accept-Encoding"] = "identity"
        transport = None if self._transport_factory is None else self._transport_factory()
        try:
            async with (
                httpx.AsyncClient(
                    transport=transport, follow_redirects=False, trust_env=False, timeout=None
                ) as client,
                client.stream("POST", self._url, headers=headers, content=payload) as response,
            ):
                response.raise_for_status()
                encoding = response.headers.get("content-encoding", "identity").strip().lower()
                if encoding != "identity":
                    raise ValueError("unsupported provider content encoding")
                length = response.headers.get("content-length")
                if length is not None:
                    if not length.isascii() or not length.isdecimal() or len(length) > 12:
                        raise ValueError("invalid provider content length")
                    if int(length) > MAX_HTTP_RESPONSE_BYTES:
                        raise ValueError("provider response exceeds limit")
                body = bytearray()
                async for chunk in response.aiter_raw(chunk_size=65_536):
                    if len(body) + len(chunk) > MAX_HTTP_RESPONSE_BYTES:
                        raise ValueError("provider response exceeds limit")
                    body.extend(chunk)
                return _normalize(json.loads(body))
        except httpx.TimeoutException:
            raise TimeoutError("provider timeout") from None
