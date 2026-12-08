"""Explicit provider composition and bounded text generation."""

import asyncio
import math
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

from app.ai.fake import FakeMode, FakeResponse, FakeTextProvider
from app.ai.openai_compatible import OpenAICompatibleProvider, validate_local_base_url
from app.ai.provider import (
    GenerationTimeoutError,
    InvalidConfigurationError,
    InvalidInputError,
    ProviderFailureError,
    TextProvider,
    TextRequest,
    TextResponse,
)

MAX_TEXT_CHARACTERS = 262_144


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    provider: str
    model: str
    timeout_seconds: float = 5.0
    base_url: str | None = None
    api_key: str | None = field(default=None, repr=False)

    def validate(self) -> None:
        if (
            not isinstance(self.provider, str)
            or self.provider not in {"fake", "openai-compatible"}
            or not isinstance(self.model, str)
            or not self.model.strip()
            or len(self.model) > 200
            or isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise InvalidConfigurationError("AI provider configuration is invalid or unsupported")
        if self.provider == "openai-compatible":
            validate_local_base_url(self.base_url)
            if self.api_key is not None and (
                not isinstance(self.api_key, str)
                or not self.api_key
                or not self.api_key.isascii()
                or any(ord(char) < 33 or ord(char) == 127 for char in self.api_key)
            ):
                raise InvalidConfigurationError(
                    "AI provider configuration is invalid or unsupported"
                )


class TextGenerationService:
    def __init__(self, config: ProviderConfig, provider: TextProvider) -> None:
        config.validate()
        self._config = config
        self._provider = provider

    async def generate(self, request: TextRequest) -> TextResponse:
        self._config.validate()
        if not isinstance(request, TextRequest) or not isinstance(request.text, str):
            raise InvalidInputError("Text generation request is invalid")
        if not request.text.strip() or len(request.text) > MAX_TEXT_CHARACTERS:
            raise InvalidInputError("Text generation request is invalid")
        try:
            async with asyncio.timeout(self._config.timeout_seconds):
                return await self._provider.generate(request)
        except TimeoutError:
            raise GenerationTimeoutError("Text generation timed out") from None
        except InvalidInputError:
            raise
        except Exception:
            raise ProviderFailureError("Text generation provider failed") from None


def build_text_service(
    config: ProviderConfig,
    *,
    fake_mode: FakeMode = "success",
    fake_response: FakeResponse = "Resposta simulada.",
    transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
) -> TextGenerationService:
    config.validate()
    if fake_mode not in {"success", "timeout", "failure"}:
        raise InvalidConfigurationError("AI provider configuration is invalid or unsupported")
    if config.provider == "fake":
        return TextGenerationService(
            config, FakeTextProvider(config.model, mode=fake_mode, response_text=fake_response)
        )
    return TextGenerationService(
        config,
        OpenAICompatibleProvider(
            base_url=config.base_url,
            model=config.model,
            api_key=config.api_key,
            transport_factory=transport_factory,
        ),
    )
