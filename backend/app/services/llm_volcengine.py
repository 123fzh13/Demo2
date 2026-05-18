import json
import re
from typing import Any

from langchain_openai import ChatOpenAI

from app.core.config import get_settings
from app.graph.state import AgentState


class VolcengineLLMService:
    def __init__(self) -> None:
        settings = get_settings()
        api_key = settings.volcengine_api_key.strip()
        if not api_key:
            raise ValueError("VOLCENGINE_API_KEY 未配置，无法调用火山引擎 LLM")

        self.llm = ChatOpenAI(
            model=settings.volcengine_model,
            temperature=settings.volcengine_temperature,
            api_key=api_key,
            base_url=settings.volcengine_base_url,
        )

    async def plan_topics(self, topic_direction: str) -> list[str]:
        prompt = f"""
你是教育培训公司的 AI 内容运营策划。
请基于下面的内容方向，生成 3 到 5 个适合微信公众号技术文章/小红书内容延展的中文选题。

内容方向：
{topic_direction}

要求：
1. 选题要具体，适合技术读者点击。
2. 不要解释。
3. 只返回 JSON 字符串数组，例如 ["选题1", "选题2", "选题3"]。
""".strip()
        content = await self._ainvoke_text(prompt)
        topics = self._parse_string_list(content)
        if not topics:
            raise ValueError(f"火山引擎返回的选题无法解析: {content}")
        return topics[:5]

    async def write_draft(self, state: AgentState) -> str:
        selected_topic = state.get("selected_topic", "").strip()
        feedback = state.get("review_feedback", "").strip()
        feedback_instruction = (
            f"\n本次是审稿驳回后的重写，请根据这条修改意见调整文章：{feedback}\n"
            if feedback
            else ""
        )
        prompt = f"""
你是资深 Python / AI Agent 技术作者，请为教育培训公司的内容运营场景撰写一篇微信公众号技术文章草稿。

选题：
{selected_topic}
{feedback_instruction}
写作要求：
1. 中文输出，面向有 Python 基础的技术学习者。
2. 结构清晰，包含标题、导语、正文小节、结尾。
3. 内容贴近工程实践，不要编造真实客户案例。
4. 字数控制在 500 到 900 字。
5. 如果存在审稿修改意见，文章开头必须加上“【根据意见已修改】”。
""".strip()
        article = await self._ainvoke_text(prompt)
        if feedback and not article.startswith("【根据意见已修改】"):
            article = f"【根据意见已修改】\n\n{article}"
        if not feedback and article.startswith("【根据意见已修改】"):
            article = article.removeprefix("【根据意见已修改】").lstrip()
        return article

    async def extract_visual_points(self, article_content: str) -> list[str]:
        prompt = f"""
你是技术内容视觉策划。请从下面这篇文章中提炼 3 个适合生成配图的中文画面描述。

文章：
{article_content}

要求：
1. 每个描述都要具体，可直接交给图片生成模型。
2. 不要生成图片，不要返回 URL。
3. 只返回 JSON 字符串数组，例如 ["封面图：...", "配图一：...", "配图二：..."]。
""".strip()
        content = await self._ainvoke_text(prompt)
        points = self._parse_string_list(content)
        if not points:
            raise ValueError(f"火山引擎返回的配图文案无法解析: {content}")
        return points[:5]

    async def _ainvoke_text(self, prompt: str) -> str:
        response = await self.llm.ainvoke(
            [
                ("system", "你是严谨、实用的中文技术内容助手。"),
                ("human", prompt),
            ]
        )
        return self._content_to_text(response.content).strip()

    @staticmethod
    def _content_to_text(content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    text = item.get("text") or item.get("content") or ""
                    if text:
                        parts.append(str(text))
            return "\n".join(parts)
        return str(content)

    @staticmethod
    def _parse_string_list(content: str) -> list[str]:
        text = content.strip()
        fenced = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL)
        if fenced:
            text = fenced.group(1).strip()

        parsed: Any | None = None
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"\[[\s\S]*\]", text)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                except json.JSONDecodeError:
                    parsed = None

        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
        if isinstance(parsed, dict):
            for value in parsed.values():
                if isinstance(value, list):
                    return [str(item).strip() for item in value if str(item).strip()]

        lines = [
            re.sub(r"^\s*[-*•\d.、)）]+\s*", "", line).strip()
            for line in text.splitlines()
        ]
        return [line for line in lines if line][:5]
