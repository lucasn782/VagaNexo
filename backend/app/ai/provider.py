"""Provider-neutral text generation types and safe public errors."""

from dataclasses import dataclass, field
from typing import Protocol


class TextGenerationError(Exception):
    """Base class for sanitized generation failures."""


class InvalidInputError(TextGenerationError):
    """The generation request is invalid."""


class InvalidConfigurationError(TextGenerationError):
    """The provider configuration is invalid or unsupported."""


class GenerationTimeoutError(TextGenerationError):
    """The provider did not complete within the configured timeout."""


class ProviderFailureError(TextGenerationError):
    """The provider failed without exposing its internal error."""


@dataclass(frozen=True, slots=True)
class TextRequest:
    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class TokenUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class TextResponse:
    text: str = field(repr=False)
    model: str | None = None
    usage: TokenUsage | None = None


class TextProvider(Protocol):
    async def generate(self, request: TextRequest) -> TextResponse: ...
