"""On-demand mapping from application settings; no automatic environment access."""

from collections.abc import Callable

import httpx

from app.ai.fake import FakeResponse
from app.ai.service import ProviderConfig, TextGenerationService, build_text_service
from app.core.config import Settings


def provider_config_from_settings(settings: Settings) -> ProviderConfig:
    key = settings.ai_api_key.get_secret_value()
    config = ProviderConfig(
        provider=settings.ai_provider,
        model=settings.ai_model,
        base_url=settings.ai_base_url,
        api_key=key or None,
    )
    config.validate()
    return config


def text_service_from_settings(
    settings: Settings,
    *,
    fake_response: FakeResponse = "Resposta simulada.",
    transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
) -> TextGenerationService:
    return build_text_service(
        provider_config_from_settings(settings),
        fake_response=fake_response,
        transport_factory=transport_factory,
    )
