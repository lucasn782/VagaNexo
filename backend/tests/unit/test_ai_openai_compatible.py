"""Local-only provider tests through the service and a simulated HTTP transport."""

import asyncio
import json
import logging
import traceback
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from examples.mock_http import StreamingMockTransport

from app.ai.provider import (
    GenerationTimeoutError,
    InvalidConfigurationError,
    ProviderFailureError,
    TextRequest,
    TextResponse,
    TokenUsage,
)
from app.ai.service import ProviderConfig, build_text_service


class TrackingTransport(httpx.AsyncBaseTransport):
    def __init__(self, handler: Callable[..., Any]) -> None:
        self.inner = StreamingMockTransport(handler)
        self.closed = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        self.closed = True
        await self.inner.aclose()


def service_for(handler: Callable[..., Any], **config: Any) -> tuple[Any, list[TrackingTransport]]:
    transports: list[TrackingTransport] = []

    def create() -> TrackingTransport:
        transport = TrackingTransport(handler)
        transports.append(transport)
        return transport

    settings = {
        "provider": "openai-compatible",
        "model": "local-model",
        "base_url": "http://127.0.0.1:1234/v1",
    }
    settings.update(config)
    return build_text_service(ProviderConfig(**settings), transport_factory=create), transports


@pytest.mark.parametrize("base_url", ["http://127.0.0.1:1234", "http://127.0.0.1:1234/v1/"])
def test_service_success_and_wire_contract(base_url: str) -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Resposta fictícia"}}],
                "model": "returned-model",
                "usage": {"prompt_tokens": 4, "completion_tokens": 2},
            },
        )

    service, transports = service_for(handle, base_url=base_url, api_key="synthetic-token")
    result = asyncio.run(service.generate(TextRequest("prompt fictício")))
    assert result == TextResponse("Resposta fictícia", "returned-model", TokenUsage(4, 2))
    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == "http://127.0.0.1:1234/v1/chat/completions"
    assert request.method == "POST"
    assert request.headers["authorization"] == "Bearer synthetic-token"
    assert json.loads(request.content) == {
        "model": "local-model",
        "messages": [{"role": "user", "content": "prompt fictício"}],
        "stream": False,
    }
    assert len(transports) == 1 and transports[0].closed


def test_missing_optional_metadata_stays_absent() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        assert request.url.host == "127.0.0.1"
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    service, transports = service_for(handle, base_url="http://localhost:1234/v1")
    assert asyncio.run(service.generate(TextRequest("fictional"))) == TextResponse("ok")
    assert transports[0].closed


def test_ipv6_loopback_is_supported() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://[::1]:1234/v1/chat/completions"
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    service, transports = service_for(handle, base_url="http://[::1]:1234/v1")
    assert asyncio.run(service.generate(TextRequest("fictional"))) == TextResponse("ok")
    assert transports[0].closed


@pytest.mark.parametrize(
    "base_url",
    [
        None,
        "",
        "http://example.com/v1",
        "http://192.168.1.2/v1",
        "http://127.0.0.1.evil.test/v1",
        "http://user:secret@127.0.0.1/v1",
        "http://127.0.0.1/v1?key=secret",
        "http://127.0.0.1/v1/chat/completions",
        "http://127.0.0.1:99999/v1",
        "http://localhost\n.evil/v1",
    ],
)
def test_invalid_url_fails_before_transport_is_created(base_url: Any) -> None:
    calls = 0

    def create() -> httpx.AsyncBaseTransport:
        nonlocal calls
        calls += 1
        return StreamingMockTransport(lambda _: httpx.Response(200))

    with pytest.raises(InvalidConfigurationError):
        build_text_service(
            ProviderConfig("openai-compatible", "model", base_url=base_url),
            transport_factory=create,
        )
    assert calls == 0


@pytest.mark.parametrize("model,api_key", [(" ", None), ("model", "bad\nsecret"), ("model", "")])
def test_invalid_model_or_key_is_rejected(model: str, api_key: str | None) -> None:
    with pytest.raises(InvalidConfigurationError):
        build_text_service(
            ProviderConfig("openai-compatible", model, base_url="http://127.0.0.1", api_key=api_key)
        )


@pytest.mark.parametrize("status", [302, 400, 500])
def test_http_failure_or_redirect_does_not_retry(status: int) -> None:
    calls: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            status, headers={"Location": "http://example.com/forbidden"}, text="private diagnostics"
        )

    service, transports = service_for(handle)
    with pytest.raises(ProviderFailureError):
        asyncio.run(service.generate(TextRequest("fictional")))
    assert len(calls) == 1 and transports[0].closed


@pytest.mark.parametrize(
    "payload",
    [
        b"not-json",
        b"{}",
        b'{"choices":[{"message":{"content":" "}}]}',
        b'{"choices":[{"message":{"content":"ok"}}],"usage":{"prompt_tokens":true}}',
        b'{"choices":[{"message":{"content":"ok"}}],"model":12}',
    ],
)
def test_invalid_response_is_sanitized(payload: bytes) -> None:
    service, transports = service_for(lambda _: httpx.Response(200, content=payload))
    with pytest.raises(ProviderFailureError):
        asyncio.run(service.generate(TextRequest("fictional")))
    assert transports[0].closed


@pytest.mark.parametrize(
    "error,expected",
    [
        (httpx.ConnectError("private"), ProviderFailureError),
        (httpx.ReadTimeout("private"), GenerationTimeoutError),
    ],
)
def test_transport_failure_and_timeout_are_normalized(
    error: Exception, expected: type[Exception]
) -> None:
    def fail(_: httpx.Request) -> httpx.Response:
        raise error

    service, transports = service_for(fail)
    with pytest.raises(expected):
        asyncio.run(service.generate(TextRequest("fictional")))
    assert transports[0].closed


def test_cancellation_closes_client() -> None:
    async def scenario() -> None:
        started = asyncio.Event()

        async def handle(_: httpx.Request) -> httpx.Response:
            started.set()
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

        service, transports = service_for(handle)
        task = asyncio.create_task(service.generate(TextRequest("fictional")))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(transports) == 1 and transports[0].closed

    asyncio.run(scenario())


def test_service_deadline_closes_client() -> None:
    async def scenario() -> None:
        async def handle(_: httpx.Request) -> httpx.Response:
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

        service, transports = service_for(handle, timeout_seconds=1e-8)
        with pytest.raises(GenerationTimeoutError):
            await service.generate(TextRequest("fictional"))
        assert len(transports) == 1 and transports[0].closed

    asyncio.run(scenario())


def test_failure_logs_and_error_hide_sensitive_values(caplog: pytest.LogCaptureFixture) -> None:
    secret = "synthetic-sensitive-value"

    def fail(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(secret)

    service, transports = service_for(fail, api_key=secret)
    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderFailureError) as captured:
        asyncio.run(service.generate(TextRequest(secret)))
    assert secret not in "".join(traceback.format_exception(captured.value))
    assert secret not in caplog.text
    assert transports[0].closed
