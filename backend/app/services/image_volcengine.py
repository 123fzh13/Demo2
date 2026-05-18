from typing import Any

import httpx

from app.core.config import get_settings


class VolcengineImageService:
    def __init__(self) -> None:
        settings = get_settings()
        api_key = settings.volcengine_api_key.strip()
        if not api_key:
            raise ValueError("VOLCENGINE_API_KEY 未配置，无法调用火山引擎图片生成 API")

        self.api_key = api_key
        self.base_url = settings.volcengine_base_url.rstrip("/")
        self.model = settings.volcengine_image_model
        self.size = settings.volcengine_image_size
        self.watermark = settings.volcengine_image_watermark

    async def generate_images(self, visual_points: list[str]) -> list[str]:
        image_urls: list[str] = []
        async with httpx.AsyncClient(timeout=180) as client:
            for point in visual_points:
                prompt = self._build_prompt(point)
                image_urls.append(await self._generate_one(client, prompt))
        return image_urls

    async def _generate_one(self, client: httpx.AsyncClient, prompt: str) -> str:
        response = await client.post(
            f"{self.base_url}/images/generations",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "prompt": prompt,
                "response_format": "url",
                "size": self.size,
                "watermark": self.watermark,
            },
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError(
                f"火山图片生成 API 返回非 JSON 响应，status={response.status_code}"
            ) from exc

        if response.status_code >= 400:
            raise RuntimeError(f"火山图片生成 API 调用失败: {payload}")

        url = self._extract_image_url(payload)
        if not url:
            raise RuntimeError(f"火山图片生成 API 未返回图片 URL: {payload}")
        return url

    @staticmethod
    def _build_prompt(visual_point: str) -> str:
        return (
            f"{visual_point}\n"
            "画面要求：适合微信公众号技术文章和小红书配图，清晰、专业、现代科技感；"
            "避免出现乱码文字、错误代码和真实公司商标。"
        )

    @staticmethod
    def _extract_image_url(payload: dict[str, Any]) -> str:
        data = payload.get("data")
        if not isinstance(data, list):
            return ""
        for item in data:
            if isinstance(item, dict):
                url = item.get("url")
                if isinstance(url, str) and url.strip():
                    return url.strip()
        return ""
