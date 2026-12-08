from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from examples.ai_local import (
    DEFAULT_LOCAL_MAX_TOKENS,
    DEFAULT_LOCAL_TIMEOUT_SECONDS,
    build_parser,
)
from examples.job_local import build_parser as build_job_parser
from examples.local_provider import build_local_text_service
from examples.mock_http import StreamingMockTransport
from examples.resume_flow import JOB, JOB_OUTPUT, PROFILE, RESUME, RESUME_OUTPUT
from examples.resume_local import build_parser as build_resume_parser

from app.ai.composition import provider_config_from_settings
from app.ai.job_intelligence import JobIntelligence
from app.ai.provider import (
    GenerationTimeoutError,
    InvalidConfigurationError,
    ProviderFailureError,
    TextRequest,
)
from app.ai.resume_intelligence import ResumeIntelligence
from app.core.config import Settings


class TrackingTransport(httpx.AsyncBaseTransport):
    def __init__(self, handler):
        self.inner = StreamingMockTransport(handler)
        self.closed = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        self.closed = True
        await self.inner.aclose()


def test_ai_local_cli_uses_sixty_second_default_and_accepts_explicit_timeout() -> None:
    parser = build_parser()
    defaults = parser.parse_args(
        ["--base-url", "http://127.0.0.1:1234/v1", "--model", "synthetic-model", "--mock"]
    )
    explicit = parser.parse_args(
        [
            "--base-url",
            "http://127.0.0.1:1234/v1",
            "--model",
            "synthetic-model",
            "--mock",
            "--timeout-seconds",
            "60",
        ]
    )
    assert defaults.timeout_seconds == DEFAULT_LOCAL_TIMEOUT_SECONDS == 60.0
    assert defaults.max_tokens == DEFAULT_LOCAL_MAX_TOKENS == 64
    assert defaults.disable_thinking is False
    assert explicit.timeout_seconds == 60.0
    native = parser.parse_args(
        [
            "--base-url",
            "http://127.0.0.1:1234/v1",
            "--model",
            "synthetic-model",
            "--run-local",
            "--disable-thinking",
        ]
    )
    assert native.disable_thinking is True
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "--base-url",
                "http://127.0.0.1:1234/v1",
                "--model",
                "synthetic-model",
                "--mock",
                "--timeout-seconds",
                "301",
            ]
        )
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "--base-url",
                "http://127.0.0.1:1234/v1",
                "--model",
                "synthetic-model",
                "--mock",
                "--max-tokens",
                "4097",
            ]
        )


def test_ai_local_example_passes_documented_token_limit_in_request() -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Olá, mundo fictício!"}}]},
        )

    service = build_local_text_service(
        base_url="http://127.0.0.1:1234/v1",
        model="synthetic-model",
        max_tokens=64,
        transport_factory=lambda: StreamingMockTransport(handle),
    )

    response = asyncio.run(service.generate(TextRequest("Responda com uma saudação fictícia.")))

    assert response.text == "Olá, mundo fictício!"
    assert len(requests) == 1
    assert str(requests[0].url) == "http://127.0.0.1:1234/v1/chat/completions"
    assert json.loads(requests[0].content)["max_tokens"] == 64
    assert "reasoning" not in json.loads(requests[0].content)


def test_local_example_provider_uses_process_api_key_without_logging_it(
    monkeypatch, caplog
) -> None:
    synthetic_key = "synthetic-local-test-key"
    monkeypatch.setenv("AI_API_KEY", synthetic_key)
    requests: list[httpx.Request] = []
    settings = Settings(
        _env_file=None,
        ai_provider="openai-compatible",
        ai_base_url="http://127.0.0.1:1234/v1",
        ai_model="synthetic-model",
    )
    assert synthetic_key not in repr(provider_config_from_settings(settings))

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Resposta sintética."}}]},
        )

    service = build_local_text_service(
        base_url="http://127.0.0.1:1234/v1",
        model="synthetic-model",
        transport_factory=lambda: StreamingMockTransport(handle),
    )

    response = asyncio.run(service.generate(TextRequest("Prompt inteiramente fictício.")))

    assert response.text == "Resposta sintética."
    assert len(requests) == 1
    assert requests[0].headers["authorization"] == f"Bearer {synthetic_key}"
    assert synthetic_key not in caplog.text


def test_ai_local_example_timeout_is_bounded_and_cancels_mock_transport() -> None:
    class BlockingTransport(httpx.AsyncBaseTransport):
        requests = 0
        closed = False

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            self.requests += 1
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

        async def aclose(self) -> None:
            self.closed = True

    transport = BlockingTransport()
    service = build_local_text_service(
        base_url="http://127.0.0.1:1234/v1",
        model="synthetic-model",
        timeout_seconds=0.1,
        transport_factory=lambda: transport,
    )

    with pytest.raises(GenerationTimeoutError, match="generation timed out"):
        asyncio.run(service.generate(TextRequest("Prompt inteiramente fictício.")))

    assert transport.requests == 1
    assert transport.closed


def test_ai_local_native_chat_disables_reasoning_with_exact_bounded_payload() -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "model_instance_id": "synthetic-model-instance",
                "output": [
                    {"type": "reasoning", "content": "must not be surfaced"},
                    {"type": "message", "content": "Olá!"},
                ],
            },
        )

    transport = TrackingTransport(handle)
    service = build_local_text_service(
        base_url="http://127.0.0.1:1234/v1",
        model="synthetic-model",
        timeout_seconds=90,
        max_tokens=512,
        disable_thinking=True,
        transport_factory=lambda: transport,
    )

    response = asyncio.run(service.generate(TextRequest("Saudação fictícia curta.")))

    assert response.text == "Olá!"
    assert response.model == "synthetic-model-instance"
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == "http://127.0.0.1:1234/api/v1/chat"
    assert json.loads(request.content) == {
        "model": "synthetic-model",
        "input": "Saudação fictícia curta.",
        "reasoning": "off",
        "max_output_tokens": 512,
        "store": False,
        "stream": False,
    }
    assert transport.closed


def test_ai_local_native_chat_sanitizes_failure_and_closes_transport() -> None:
    private_message = "synthetic-private-provider-detail"
    transport = TrackingTransport(lambda _: httpx.Response(500, text=private_message))
    service = build_local_text_service(
        base_url="http://127.0.0.1:1234/v1",
        model="synthetic-model",
        max_tokens=512,
        disable_thinking=True,
        transport_factory=lambda: transport,
    )

    with pytest.raises(ProviderFailureError) as captured:
        asyncio.run(service.generate(TextRequest("Prompt fictício.")))

    assert str(captured.value) == "Text generation provider failed"
    assert private_message not in str(captured.value)
    assert transport.closed


@pytest.mark.parametrize("parser_factory", [build_job_parser, build_resume_parser])
def test_structured_local_example_keeps_legacy_default_and_requires_native_limits(
    parser_factory,
) -> None:
    parser = parser_factory()
    defaults = parser.parse_args(
        ["--base-url", "http://127.0.0.1:1234/v1", "--model", "synthetic-model", "--mock"]
    )
    assert defaults.disable_thinking is False
    assert defaults.max_tokens is None
    assert defaults.timeout_seconds is None

    native = parser.parse_args(
        [
            "--base-url",
            "http://127.0.0.1:1234/v1",
            "--model",
            "synthetic-model",
            "--mock",
            "--disable-thinking",
            "--max-tokens",
            "512",
            "--timeout-seconds",
            "90",
        ]
    )
    assert native.disable_thinking is True
    assert native.max_tokens == 512
    assert native.timeout_seconds == 90


def test_job_intelligence_accepts_native_local_mock_response() -> None:
    async def scenario() -> None:
        def handle(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == "http://127.0.0.1:1234/api/v1/chat"
            body = json.loads(request.content)
            assert body["reasoning"] == "off"
            assert body["max_output_tokens"] == 512
            assert body["store"] is False
            prompt = body["input"]
            assert "Python" in prompt
            return httpx.Response(
                200,
                json={
                    "model_instance_id": "synthetic-model-instance",
                    "output": [
                        {
                            "type": "message",
                            "content": json.dumps(JOB_OUTPUT),
                        }
                    ],
                },
            )

        provider = build_local_text_service(
            base_url="http://127.0.0.1:1234/v1",
            model="synthetic-model",
            timeout_seconds=90,
            max_tokens=512,
            disable_thinking=True,
            transport_factory=lambda: TrackingTransport(handle),
        )
        result = await JobIntelligence(provider).extract(JOB)
        assert result.model_dump() == JOB_OUTPUT

    asyncio.run(scenario())


def test_resume_intelligence_accepts_native_local_mock_response() -> None:
    async def scenario() -> None:
        def handle(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == "http://127.0.0.1:1234/api/v1/chat"
            body = json.loads(request.content)
            assert body["reasoning"] == "off"
            assert body["max_output_tokens"] == 1024
            assert body["store"] is False
            assert "Criei" in body["input"] and "Python" in body["input"]
            return httpx.Response(
                200,
                json={
                    "model_instance_id": "synthetic-model-instance",
                    "output": [
                        {
                            "type": "message",
                            "content": json.dumps(RESUME_OUTPUT),
                        }
                    ],
                },
            )

        provider = build_local_text_service(
            base_url="http://127.0.0.1:1234/v1",
            model="synthetic-model",
            timeout_seconds=180,
            max_tokens=1024,
            disable_thinking=True,
            transport_factory=lambda: TrackingTransport(handle),
        )
        result = await ResumeIntelligence(provider).suggest(RESUME, JOB, JOB_OUTPUT, PROFILE)
        assert result.rewrites[0].excerpt in RESUME["sections"][0]["text"]
        assert result.rewrites[0].requirement_index == 0
        assert result.gaps[0].requirement_index == 1

    asyncio.run(scenario())


@pytest.mark.parametrize("timeout", [0, 0.09, 300.01, float("inf"), float("nan"), True])
def test_local_example_rejects_timeout_outside_bounds(timeout: float) -> None:
    with pytest.raises(InvalidConfigurationError, match="options are outside"):
        build_local_text_service(
            base_url="http://127.0.0.1:1234/v1",
            model="synthetic-model",
            timeout_seconds=timeout,
            transport_factory=lambda: StreamingMockTransport(
                lambda _: httpx.Response(200, json={})
            ),
        )


@pytest.mark.parametrize("max_tokens", [0, 4097, True, 1.5])
def test_local_example_rejects_token_limit_outside_bounds(max_tokens: int) -> None:
    with pytest.raises(InvalidConfigurationError, match="options are outside"):
        build_local_text_service(
            base_url="http://127.0.0.1:1234/v1",
            model="synthetic-model",
            max_tokens=max_tokens,
        )
