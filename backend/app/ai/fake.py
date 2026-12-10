"""Deterministic in-process adapter; it performs no I/O."""

from collections.abc import Callable
from typing import Literal

from app.ai.provider import TextRequest, TextResponse

FakeMode = Literal["success", "timeout", "failure"]
FakeResponse = str | Callable[[TextRequest], str]


class FakeTextProvider:
    def __init__(
        self,
        model: str,
        *,
        mode: FakeMode = "success",
        response_text: FakeResponse = "Resposta simulada.",
    ) -> None:
        self._model = model
        self._mode = mode
        self._response_text = response_text

    async def generate(self, request: TextRequest) -> TextResponse:
        if self._mode == "timeout":
            raise TimeoutError("simulated timeout")
        if self._mode == "failure":
            raise RuntimeError("simulated provider failure")
        response = (
            self._response_text(request) if callable(self._response_text) else self._response_text
        )
        if not isinstance(response, str):
            raise TypeError("fake provider response must be text")
        return TextResponse(text=response, model=self._model)
