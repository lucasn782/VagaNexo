"""Exercise real ownership methods with an in-memory query collaborator."""

import asyncio
import json
import logging
import traceback
import uuid
from typing import Any, cast

import httpx
import pytest
from examples.mock_http import StreamingMockTransport
from examples.resume_flow import RESUME_OUTPUT
from examples.synthetic_access import DOCUMENT, OTHER, OTHER_PROFILE, OWNER, PROFILE, FixtureSession
from sqlalchemy.orm import Session

from app.ai.provider import GenerationTimeoutError, ProviderFailureError
from app.ai.resume_intelligence import InvalidResumeOutputError, ResumeIntelligence
from app.ai.service import ProviderConfig, build_text_service
from app.ai.synthetic_authorized_resume import FictionalSource, SyntheticAuthorizedResume
from app.auth.exceptions import AuthenticationRequiredError
from app.models.enums import ParsingStatus
from app.models.user import User
from app.profile.exceptions import ProfileNotFoundError, RecordNotFoundError


def actor(user_id: uuid.UUID = OWNER) -> User:
    return User(id=user_id, status="active", is_active=True)


def make_flow(
    *, provider: Any = None, status: ParsingStatus = ParsingStatus.COMPLETED
) -> tuple[Any, FictionalSource, FixtureSession]:
    source = FictionalSource()
    session = FixtureSession(status)
    selected = provider or build_text_service(
        ProviderConfig("fake", "fake-v1"), fake_response=json.dumps(RESUME_OUTPUT)
    )
    return (
        SyntheticAuthorizedResume(
            session=cast(Session, session),
            source=source,
            intelligence=ResumeIntelligence(selected),
            policy="synthetic-only",
        ),
        source,
        session,
    )


def test_owner_uses_real_ownership_and_receives_unmodified_source() -> None:
    flow, source, session = make_flow()
    result = asyncio.run(flow.suggest(actor(), PROFILE, DOCUMENT))
    assert session.queries == 2 and source.read_count == 1
    assert result.original_sections[0].text == "Criei relatórios em Python."
    assert result.rewrites[0].excerpt == "Criei relatórios em Python."
    assert result.gaps[0].requirement_index == 1


@pytest.mark.parametrize(
    "user,profile,document,status,error",
    [
        (None, PROFILE, DOCUMENT, ParsingStatus.COMPLETED, AuthenticationRequiredError),
        (actor(OTHER), PROFILE, DOCUMENT, ParsingStatus.COMPLETED, ProfileNotFoundError),
        (actor(), OTHER_PROFILE, DOCUMENT, ParsingStatus.COMPLETED, RecordNotFoundError),
        (actor(), PROFILE, uuid.UUID(int=99), ParsingStatus.COMPLETED, RecordNotFoundError),
        (actor(), PROFILE, DOCUMENT, ParsingStatus.FAILED, RecordNotFoundError),
        (
            User(id=OWNER, status="disabled", is_active=False),
            PROFILE,
            DOCUMENT,
            ParsingStatus.COMPLETED,
            AuthenticationRequiredError,
        ),
    ],
)
def test_denied_before_read_and_provider(
    user: Any, profile: Any, document: Any, status: Any, error: Any
) -> None:
    calls: list[httpx.Request] = []
    provider = build_text_service(
        ProviderConfig("openai-compatible", "fake", base_url="http://127.0.0.1"),
        transport_factory=lambda: StreamingMockTransport(lambda request: calls.append(request)),
    )
    flow, source, _ = make_flow(provider=provider, status=status)
    with pytest.raises(error) as captured:
        asyncio.run(flow.suggest(user, profile, document))
    assert source.read_count == 0 and not calls
    assert str(profile) not in str(captured.value) and str(document) not in str(captured.value)


def test_http_mock_payload_uses_explicit_allowlist() -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(RESUME_OUTPUT)}}]}
        )

    provider = build_text_service(
        ProviderConfig("openai-compatible", "fake", base_url="http://127.0.0.1"),
        transport_factory=lambda: StreamingMockTransport(handle),
    )
    flow, source, _ = make_flow(provider=provider)
    result = asyncio.run(flow.suggest(actor(), PROFILE, DOCUMENT))
    assert source.read_count == 1 and result.gaps[0].kind == "confirm"
    body = json.loads(requests[0].content)
    prompt = body["messages"][0]["content"]
    payload = json.loads(prompt.split("RESUME_DATA=", 1)[1])
    assert set(payload) == {"source_spans", "job", "requirements", "profile_skills"}
    assert payload["source_spans"][0]["text"] == "Criei relatórios em Python."
    for forbidden in (
        str(OWNER),
        str(PROFILE),
        str(DOCUMENT),
        "storage_key",
        "email",
        "phone",
        "address",
    ):
        assert forbidden not in prompt


@pytest.mark.parametrize(
    "mode,error", [("timeout", GenerationTimeoutError), ("failure", ProviderFailureError)]
)
def test_provider_errors_propagate(mode: Any, error: Any) -> None:
    provider = build_text_service(ProviderConfig("fake", "fake-v1"), fake_mode=mode)
    flow, _, _ = make_flow(provider=provider)
    with pytest.raises(error):
        asyncio.run(flow.suggest(actor(), PROFILE, DOCUMENT))


def test_invalid_model_output_and_policy_rejection() -> None:
    provider = build_text_service(ProviderConfig("fake", "fake-v1"), fake_response="invalid")
    flow, _, _ = make_flow(provider=provider)
    with pytest.raises(InvalidResumeOutputError):
        asyncio.run(flow.suggest(actor(), PROFILE, DOCUMENT))
    with pytest.raises(ValueError, match="synthetic policy"):
        SyntheticAuthorizedResume(
            session=cast(Session, FixtureSession()),
            source=FictionalSource(),
            intelligence=ResumeIntelligence(provider),
            policy="real",
        )
    with pytest.raises(ValueError, match="synthetic policy"):
        SyntheticAuthorizedResume(
            session=Session(),
            source=FictionalSource(),
            intelligence=ResumeIntelligence(provider),
            policy="synthetic-only",
        )


def test_invalid_output_is_sanitized_at_boundary(caplog: pytest.LogCaptureFixture) -> None:
    secret = "synthetic-private-output"
    provider = build_text_service(ProviderConfig("fake", "fake-v1"), fake_response=secret)
    flow, _, _ = make_flow(provider=provider)
    with caplog.at_level(logging.DEBUG), pytest.raises(InvalidResumeOutputError) as caught:
        asyncio.run(flow.suggest(actor(), PROFILE, DOCUMENT))
    assert secret not in "".join(traceback.format_exception(caught.value))
    assert secret not in caplog.text


def test_cancellation_propagates() -> None:
    async def scenario() -> None:
        started = asyncio.Event()

        async def handler(_: httpx.Request) -> httpx.Response:
            started.set()
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

        provider = build_text_service(
            ProviderConfig("openai-compatible", "fake", base_url="http://127.0.0.1"),
            transport_factory=lambda: StreamingMockTransport(handler),
        )
        flow, _, _ = make_flow(provider=provider)
        task = asyncio.create_task(flow.suggest(actor(), PROFILE, DOCUMENT))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
