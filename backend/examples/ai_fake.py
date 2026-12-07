"""Run with: python -m examples.ai_fake"""

import asyncio

from app.ai.provider import TextRequest
from app.ai.service import ProviderConfig, build_text_service


async def main() -> None:
    service = build_text_service(ProviderConfig(provider="fake", model="fake-v1"))
    response = await service.generate(TextRequest(text="Conteúdo fictício para demonstração."))
    print(response.text)
    print(f"Modelo: {response.model}")


if __name__ == "__main__":
    asyncio.run(main())
