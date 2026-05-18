from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings
from app.graph.state import AgentState
from app.services.llm_mock import MockLLMService
from app.services.llm_volcengine import VolcengineLLMService


class TextLLMService(Protocol):
    async def plan_topics(self, topic_direction: str) -> list[str]:
        ...

    async def write_draft(self, state: AgentState) -> str:
        ...

    async def extract_visual_points(self, article_content: str) -> list[str]:
        ...


@lru_cache
def get_llm_service() -> TextLLMService:
    settings = get_settings()
    provider = settings.text_llm_provider.strip().lower()

    if provider == "mock":
        return MockLLMService()
    if provider == "volcengine":
        return VolcengineLLMService()
    if provider == "auto":
        if settings.volcengine_api_key.strip():
            return VolcengineLLMService()
        return MockLLMService()

    raise ValueError("TEXT_LLM_PROVIDER 只能是 auto / mock / volcengine")
