"""Deterministic in-process adapter; it performs no I/O."""

from typing import Literal

from app.ai.provider import TextRequest, TextResponse

FakeMode = Literal["success", "timeout", "failure"]


class FakeTextProvider:
    def __init__(
        self, model: str, *, mode: FakeMode = "success", response_text: str = "Resposta simulada."
    ) -> None:
        self._model = model
        self._mode = mode
        self._response_text = response_text

    async def generate(self, request: TextRequest) -> TextResponse:
        if self._mode == "timeout":
            raise TimeoutError("simulated timeout")
        if self._mode == "failure":
            raise RuntimeError("simulated provider failure")
        return TextResponse(text=self._response_text, model=self._model)
