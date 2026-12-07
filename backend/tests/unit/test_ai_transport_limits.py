"""Byte budgets on the serialized request and uncompressed raw HTTP response."""

import asyncio
import gzip
import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from examples.mock_http import StreamingMockTransport

from app.ai.openai_compatible import MAX_HTTP_REQUEST_BYTES, MAX_HTTP_RESPONSE_BYTES
from app.ai.provider import InvalidInputError, ProviderFailureError, TextRequest
from app.ai.service import MAX_TEXT_CHARACTERS, ProviderConfig, build_text_service


class Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks
        self.closed = False
        self.reads = 0

    async def __aiter__(self) -> Any:
        self.reads += 1
        for chunk in self.chunks:
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


def make(handler: Any) -> Any:
    return build_text_service(
        ProviderConfig("openai-compatible", "m", base_url="http://127.0.0.1"),
        transport_factory=lambda: StreamingMockTransport(handler),
    )


def response_bytes(text: str) -> bytes:
    return json.dumps({"choices": [{"message": {"content": text}}]}, ensure_ascii=False).encode()


def test_text_exact_limit_and_above_before_provider() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=response_bytes("ok"))

    provider = make(handler)
    assert asyncio.run(provider.generate(TextRequest("x" * MAX_TEXT_CHARACTERS))).text == "ok"
    with pytest.raises(InvalidInputError):
        asyncio.run(provider.generate(TextRequest("x" * (MAX_TEXT_CHARACTERS + 1))))
    assert len(calls) == 1


def test_http_exact_bytes_and_above_with_unicode_and_escaping() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=response_bytes("ok"))

    provider = make(handler)
    # NUL needs six JSON bytes; the remaining ASCII pad reaches the exact wire budget.
    empty = json.dumps(
        {"model": "m", "messages": [{"role": "user", "content": ""}], "stream": False},
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    count = min(MAX_TEXT_CHARACTERS - 1, (MAX_HTTP_REQUEST_BYTES - len(empty)) // 6)
    pad = MAX_HTTP_REQUEST_BYTES - len(empty) - count * 6
    text = "\x00" * count + "x" * pad
    assert len(text) <= MAX_TEXT_CHARACTERS
    asyncio.run(provider.generate(TextRequest(text)))
    assert len(calls[0].content) == MAX_HTTP_REQUEST_BYTES
    with pytest.raises(InvalidInputError):
        asyncio.run(provider.generate(TextRequest(text + "é")))
    assert len(calls) == 1


@pytest.mark.parametrize("compressed", [False])
def test_response_decoded_limit_and_closed(compressed: bool) -> None:
    prefix = b'{"choices":[{"message":{"content":"'
    suffix = b'"}}]}'
    body = prefix + b"x" * (MAX_HTTP_RESPONSE_BYTES - len(prefix) - len(suffix)) + suffix
    streams: list[Chunks] = []

    def handler(_: httpx.Request) -> httpx.Response:
        wire = gzip.compress(body) if compressed else body
        stream = Chunks([wire[:7], wire[7:]])
        streams.append(stream)
        return httpx.Response(
            200, headers={"Content-Encoding": "gzip"} if compressed else {}, stream=stream
        )

    assert asyncio.run(make(handler).generate(TextRequest("fictional"))).text
    assert streams[0].closed


def test_compression_is_rejected_before_body_is_read() -> None:
    stream = Chunks([gzip.compress(b"fictional")])
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=stream)

    with pytest.raises(ProviderFailureError):
        asyncio.run(make(handler).generate(TextRequest("fictional")))
    assert requests[0].headers["accept-encoding"] == "identity"
    assert stream.reads == 0 and stream.closed


@pytest.mark.parametrize("length", [None, "1", str(MAX_HTTP_RESPONSE_BYTES + 1)])
def test_response_length_is_only_an_early_rejection(length: str | None) -> None:
    body = response_bytes("ok")
    stream = Chunks([body[:3], body[3:9], body[9:]])
    headers = {} if length is None else {"Content-Length": length}
    provider = make(lambda _: httpx.Response(200, headers=headers, stream=stream))
    if length == str(MAX_HTTP_RESPONSE_BYTES + 1):
        with pytest.raises(ProviderFailureError):
            asyncio.run(provider.generate(TextRequest("fictional")))
        assert stream.reads == 0
    else:
        assert asyncio.run(provider.generate(TextRequest("fictional"))).text == "ok"
    assert stream.closed


def test_invalid_json_closes_stream() -> None:
    stream = Chunks([b"{invalid"])
    with pytest.raises(ProviderFailureError):
        asyncio.run(make(lambda _: httpx.Response(200, stream=stream)).generate(TextRequest("x")))
    assert stream.closed


@pytest.mark.parametrize("compressed", [False, True])
def test_oversized_decoded_response_closes_without_parsing(
    compressed: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    streams: list[Chunks] = []

    def handler(_: httpx.Request) -> httpx.Response:
        raw = b"x" * (MAX_HTTP_RESPONSE_BYTES + 1)
        wire = gzip.compress(raw) if compressed else raw
        stream = Chunks([wire[:8], wire[8:]])
        streams.append(stream)
        headers = {"Content-Length": "1"}
        if compressed:
            headers["Content-Encoding"] = "gzip"
        return httpx.Response(200, headers=headers, stream=stream)

    def forbidden(_: Any) -> Any:
        raise AssertionError("parser must not run")

    monkeypatch.setattr(
        "app.ai.openai_compatible.json", SimpleNamespace(dumps=json.dumps, loads=forbidden)
    )
    with pytest.raises(ProviderFailureError):
        asyncio.run(make(handler).generate(TextRequest("fictional")))
    assert streams[0].closed


def test_read_failure_closes_stream() -> None:
    class Broken(Chunks):
        async def __aiter__(self) -> Any:
            yield b"part"
            raise httpx.ReadError("synthetic")

    stream = Broken([])
    with pytest.raises(ProviderFailureError):
        asyncio.run(make(lambda _: httpx.Response(200, stream=stream)).generate(TextRequest("x")))
    assert stream.closed


def test_cancel_during_read_closes_stream() -> None:
    async def scenario() -> None:
        started = asyncio.Event()

        class Blocking(Chunks):
            async def __aiter__(self) -> Any:
                started.set()
                await asyncio.Event().wait()
                yield b"unreachable"

        stream = Blocking([])
        task = asyncio.create_task(
            make(lambda _: httpx.Response(200, stream=stream)).generate(TextRequest("x"))
        )
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert stream.closed

    asyncio.run(scenario())
