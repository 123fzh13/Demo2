from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings
from app.services.image_mock import MockImageService
from app.services.image_volcengine import VolcengineImageService


class ImageGenerationService(Protocol):
    async def generate_images(self, visual_points: list[str]) -> list[str]:
        ...


@lru_cache
def get_image_service() -> ImageGenerationService:
    settings = get_settings()
    provider = settings.image_provider.strip().lower()

    if provider == "mock":
        return MockImageService()
    if provider == "volcengine":
        return VolcengineImageService()
    if provider == "auto":
        if settings.volcengine_api_key.strip():
            return VolcengineImageService()
        return MockImageService()

    raise ValueError("IMAGE_PROVIDER 只能是 auto / mock / volcengine")
