"""Offline contract and service tests; no application/database fixtures are loaded."""

import asyncio
import logging
import socket
import traceback
from collections.abc import Callable
from typing import Any

import pytest

from app.ai.fake import FakeTextProvider
from app.ai.provider import (
    GenerationTimeoutError,
    InvalidConfigurationError,
    InvalidInputError,
    ProviderFailureError,
    TextProvider,
    TextRequest,
    TextResponse,
    TokenUsage,
)
from app.ai.service import ProviderConfig, TextGenerationService, build_text_service


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture
def provider_factory() -> Callable[[], TextProvider]:
    return lambda: FakeTextProvider("fake-v1")


def test_provider_contract(provider_factory: Callable[[], TextProvider]) -> None:
    """Reusable contract: any future adapter supplies its own factory and expectations."""
    provider = provider_factory()
    response = run(provider.generate(TextRequest("fictional input")))
    assert isinstance(response, TextResponse)
    assert isinstance(response.text, str) and response.text
    assert response.model is None or isinstance(response.model, str)
    assert response.usage is None or isinstance(response.usage, TokenUsage)


def test_fake_is_deterministic_and_does_not_invent_usage() -> None:
    service = build_text_service(ProviderConfig("fake", "fake-v1"))
    first = run(service.generate(TextRequest("fictional input")))
    second = run(service.generate(TextRequest("different fictional input")))
    assert first == second == TextResponse("Resposta simulada.", model="fake-v1")
    assert first.usage is None


def test_service_preserves_available_provider_metadata() -> None:
    expected = TextResponse("fictional output", "model-v2", TokenUsage(7, 3))

    class MeasuredProvider:
        async def generate(self, request: TextRequest) -> TextResponse:
            return expected

    service = TextGenerationService(ProviderConfig("fake", "fake-v1"), MeasuredProvider())
    assert run(service.generate(TextRequest("fictional input"))) == expected


def test_invalid_request_is_rejected_before_provider_invocation() -> None:
    class CountingProvider:
        calls = 0

        async def generate(self, request: TextRequest) -> TextResponse:
            self.calls += 1
            return TextResponse("fictional output")

    provider = CountingProvider()
    service = TextGenerationService(ProviderConfig("fake", "fake-v1"), provider)
    with pytest.raises(InvalidInputError):
        run(service.generate(TextRequest(" ")))
    assert provider.calls == 0


@pytest.mark.parametrize("text", ["", "  \n\t", None, 12])
def test_invalid_input_is_sanitized(text: Any) -> None:
    service = build_text_service(ProviderConfig("fake", "fake-v1"))
    with pytest.raises(InvalidInputError, match="request is invalid"):
        run(service.generate(TextRequest(text)))


@pytest.mark.parametrize(
    "config",
    [
        ProviderConfig("unsupported-secret", "fake-v1"),
        ProviderConfig("fake", " "),
        ProviderConfig("fake", "fake-v1", 0),
        ProviderConfig("fake", "fake-v1", float("nan")),
        ProviderConfig("fake", "fake-v1", float("inf")),
        ProviderConfig("fake", "fake-v1", True),
    ],
)
def test_invalid_configuration_fails_before_provider_call(config: ProviderConfig) -> None:
    with pytest.raises(InvalidConfigurationError) as error:
        build_text_service(config)
    assert "unsupported-secret" not in str(error.value)


@pytest.mark.parametrize(
    ("mode", "error"),
    [("timeout", GenerationTimeoutError), ("failure", ProviderFailureError)],
)
def test_fake_failures_are_normalized(mode: Any, error: type[Exception]) -> None:
    service = build_text_service(ProviderConfig("fake", "fake-v1"), fake_mode=mode)
    with pytest.raises(error):
        run(service.generate(TextRequest("fictional input")))


def test_cancellation_propagates() -> None:
    async def scenario() -> None:
        started = asyncio.Event()

        class BlockingProvider:
            async def generate(self, request: TextRequest) -> TextResponse:
                started.set()
                await asyncio.Event().wait()
                raise AssertionError("unreachable")

        service = TextGenerationService(ProviderConfig("fake", "fake-v1"), BlockingProvider())
        task = asyncio.create_task(service.generate(TextRequest("fictional input")))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(scenario())


def test_service_enforces_timeout_without_waiting_for_provider() -> None:
    class BlockingProvider:
        async def generate(self, request: TextRequest) -> TextResponse:
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

    service = TextGenerationService(ProviderConfig("fake", "fake-v1", 1e-12), BlockingProvider())
    with pytest.raises(GenerationTimeoutError):
        run(service.generate(TextRequest("fictional input")))


def test_errors_and_logs_do_not_expose_content_or_provider_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "synthetic-sensitive-prompt-and-token"

    class BrokenProvider:
        async def generate(self, request: TextRequest) -> TextResponse:
            raise RuntimeError(secret)

    service = TextGenerationService(ProviderConfig("fake", "fake-v1"), BrokenProvider())
    request = TextRequest(secret)
    response = TextResponse(secret)
    assert secret not in repr(request)
    assert secret not in repr(response)
    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderFailureError) as captured:
        run(service.generate(request))
    rendered = "".join(traceback.format_exception(captured.value))
    assert secret not in rendered
    assert secret not in caplog.text


def test_fake_service_does_not_open_network(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        def forbidden(*args: Any, **kwargs: Any) -> None:
            raise AssertionError("network access attempted")

        with monkeypatch.context() as patch:
            patch.setattr(socket, "create_connection", forbidden)
            patch.setattr(socket.socket, "connect", forbidden)
            response = await build_text_service(ProviderConfig("fake", "fake-v1")).generate(
                TextRequest("fictional input")
            )
            assert response.text == "Resposta simulada."

    run(scenario())
