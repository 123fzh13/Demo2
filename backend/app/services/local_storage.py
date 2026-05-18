"""
本地生成资产存储服务。

用于把工作流产出的文章、配图文案和远程图片保存到 backend/storage，
避免火山引擎返回的临时图片 URL 过期后历史记录无法查看。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlparse

import httpx

from app.core.config import get_settings

SAFE_THREAD_ID_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def _safe_thread_id(thread_id: str) -> str:
    cleaned = SAFE_THREAD_ID_RE.sub("_", thread_id).strip("_")
    return cleaned or "unknown-thread"


def storage_root() -> Path:
    settings = get_settings()
    return Path(settings.storage_dir).resolve()


def thread_dir(thread_id: str) -> Path:
    path = storage_root() / "threads" / _safe_thread_id(thread_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _public_url(*parts: str) -> str:
    settings = get_settings()
    prefix = settings.storage_url_prefix.rstrip("/")
    cleaned = [part.strip("/").replace("\\", "/") for part in parts if part]
    return "/".join([prefix, *cleaned])


def _thread_public_url(thread_id: str, *parts: str) -> str:
    return _public_url("threads", _safe_thread_id(thread_id), *parts)


def save_article_markdown(thread_id: str, article_content: str) -> str:
    """
    保存当前文章正文，返回可由前端访问的静态 URL。
    """
    path = thread_dir(thread_id) / "article.md"
    path.write_text(article_content, encoding="utf-8")
    return _thread_public_url(thread_id, "article.md")


def save_visual_prompts(thread_id: str, visual_points: list[str]) -> str:
    """
    保存配图文案列表，返回可由前端访问的静态 URL。
    """
    path = thread_dir(thread_id) / "visual_prompts.json"
    path.write_text(
        json.dumps(visual_points, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return _thread_public_url(thread_id, "visual_prompts.json")


def save_manifest(thread_id: str, manifest: dict[str, object]) -> str:
    """
    保存本地资产清单，返回可由前端访问的静态 URL。
    """
    path = thread_dir(thread_id) / "manifest.json"
    path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return _thread_public_url(thread_id, "manifest.json")


async def persist_generated_assets(
    *,
    thread_id: str,
    article_content: str,
    visual_points: list[str],
    image_urls: list[str],
) -> dict[str, object]:
    """
    保存文章、配图文案，并把远程图片下载为本地静态文件。

    下载失败不会中断工作流，会保留原始远程 URL，并在 manifest 中记录错误。
    """
    article_url = save_article_markdown(thread_id, article_content)
    visual_prompts_url = save_visual_prompts(thread_id, visual_points)
    local_image_urls: list[str] = []
    image_records: list[dict[str, object]] = []

    async with httpx.AsyncClient(timeout=180, follow_redirects=True) as client:
        for index, source_url in enumerate(image_urls, start=1):
            local_url = source_url
            error = ""
            if source_url.startswith(get_settings().storage_url_prefix.rstrip("/") + "/"):
                local_url = source_url
            else:
                try:
                    local_url = await _download_image(
                        client=client,
                        thread_id=thread_id,
                        source_url=source_url,
                        index=index,
                    )
                except Exception as exc:  # noqa: BLE001 - 记录错误并保留原 URL
                    error = str(exc)

            local_image_urls.append(local_url)
            image_records.append(
                {
                    "index": index - 1,
                    "prompt": visual_points[index - 1] if index - 1 < len(visual_points) else "",
                    "source_url": source_url,
                    "local_url": local_url,
                    "download_error": error,
                }
            )

    manifest_url = save_manifest(
        thread_id,
        {
            "thread_id": thread_id,
            "article_url": article_url,
            "visual_prompts_url": visual_prompts_url,
            "images": image_records,
        },
    )

    return {
        "article_url": article_url,
        "visual_prompts_url": visual_prompts_url,
        "manifest_url": manifest_url,
        "image_urls": local_image_urls,
        "image_source_urls": image_urls,
    }


async def _download_image(
    *,
    client: httpx.AsyncClient,
    thread_id: str,
    source_url: str,
    index: int,
) -> str:
    if not source_url.startswith(("http://", "https://")):
        raise ValueError(f"非 HTTP 图片 URL，跳过下载: {source_url}")

    response = await client.get(source_url)
    response.raise_for_status()
    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    extension = _extension_from_content_type(content_type) or _extension_from_url(source_url)
    image_dir = thread_dir(thread_id) / "images"
    image_dir.mkdir(parents=True, exist_ok=True)
    filename = f"image_{index:02d}{extension}"
    (image_dir / filename).write_bytes(response.content)
    return _thread_public_url(thread_id, "images", filename)


def _extension_from_content_type(content_type: str) -> str:
    mapping = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
    }
    return mapping.get(content_type, "")


def _extension_from_url(url: str) -> str:
    suffix = Path(urlparse(url).path).suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        return suffix
    return ".jpg"
