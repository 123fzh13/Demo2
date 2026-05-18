"""
Mock 图片生成服务。

在 MOCK_MODE=True 时替代真实的图片生成 API（如 DALL-E / Stable Diffusion），
返回 placeholder 占位图 URL，方便在无 API Key 的情况下验证流程。
"""

from urllib.parse import quote


class MockImageService:
    """
    模拟的图片生成服务。

    使用 placehold.co 服务生成占位图 URL，每个 URL 上叠加文字标注，
    让开发者在浏览器中也能看到每张"图"对应的用途说明。

    使用方式：
        service = MockImageService()
        urls = await service.generate_images(["封面图", "配图一"])
        # urls[0] -> "https://placehold.co/1024x576/png?text=%E5%B0%81%E9%9D%A2%E5%9B%BE"
    """

    async def generate_images(self, visual_points: list[str]) -> list[str]:
        """
        根据配图描述列表生成占位图 URL。

        Args:
            visual_points: 配图描述列表，每个元素是对一张图片的文字描述

        Returns:
            占位图 URL 列表，每个 URL 包含 URL 编码后的描述文字作为叠加层。
            尺寸固定为 1024x576（16:9 宽高比），格式为 PNG。
        """
        return [
            # placehold.co 是一个在线占位图服务，支持在图片上叠加文字
            # quote() 将中文字符转为 URL 安全的百分号编码
            f"https://placehold.co/1024x576/png?text={quote(point)}"
            for point in visual_points
        ]
