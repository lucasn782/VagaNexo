"""HTTPX mock that exposes fixture bodies as streams, as a real HTTP transport does."""

import httpx


class StreamingMockTransport(httpx.MockTransport):
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await super().handle_async_request(request)
        if response.is_stream_consumed:
            return httpx.Response(
                response.status_code,
                headers=response.headers,
                stream=httpx.ByteStream(response.content),
                extensions=response.extensions,
            )
        return response
