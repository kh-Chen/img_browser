"""
缩略图 API 路由（动态生成，不缓存到磁盘）
元数据通过响应头返回：X-Image-Width, X-Image-Height, X-Image-Size
"""
import asyncio
import os

from fastapi import APIRouter, Request
from fastapi.responses import Response

from server.services.thumbnail import (
    generate_filmstrip_thumbnail,
    generate_thumbnail,
    generate_viewer_thumbnail,
)
from server.utils.image_path import resolve_image_path
from server.utils.mime import mime_for_path

router = APIRouter()

# Pillow 编解码为 CPU 密集同步工作，移出事件循环并限制并发
_PILLOW_CONCURRENCY = max(1, (os.cpu_count() or 1))
_pillow_sem = asyncio.Semaphore(_PILLOW_CONCURRENCY)


async def _run_pillow(fn, *args):
    """在线程池中运行 Pillow 同步函数，并用信号量限制并发。"""
    async with _pillow_sem:
        return await asyncio.to_thread(fn, *args)


@router.get("/api/thumbnail/{image_id}")
async def serve_thumbnail(image_id: str, request: Request):
    """瀑布流缩略图，响应头附带原图元数据"""
    full_path = resolve_image_path(request.app.state.base_dir, image_id)

    thumb_bytes, width, height, file_size = await _run_pillow(
        generate_thumbnail, full_path
    )

    headers = {
        "X-Image-Width": str(width),
        "X-Image-Height": str(height),
        "X-Image-Size": str(file_size),
    }

    if thumb_bytes:
        return Response(
            content=thumb_bytes,
            media_type="image/webp",
            headers=headers,
        )

    with open(full_path, "rb") as f:
        return Response(
            content=f.read(),
            media_type=mime_for_path(full_path),
            headers=headers,
        )


_VIEWER_CACHE = "private, max-age=86400"


@router.get("/api/viewer/{image_id}")
async def serve_viewer(image_id: str, request: Request):
    """查看器预览图（WebP，最长边由 config viewer_size 控制）"""
    full_path = resolve_image_path(request.app.state.base_dir, image_id)

    thumb_bytes = await _run_pillow(generate_viewer_thumbnail, full_path)
    if thumb_bytes:
        return Response(
            content=thumb_bytes,
            media_type="image/webp",
            headers={"Cache-Control": _VIEWER_CACHE},
        )

    with open(full_path, "rb") as f:
        return Response(
            content=f.read(),
            media_type=mime_for_path(full_path),
            headers={"Cache-Control": _VIEWER_CACHE},
        )


@router.get("/api/filmstrip/{image_id}")
async def serve_filmstrip(image_id: str, request: Request):
    """胶片条专用缩略图（固定 128px，无元数据头）"""
    full_path = resolve_image_path(request.app.state.base_dir, image_id)

    thumb_bytes = await _run_pillow(generate_filmstrip_thumbnail, full_path)
    if thumb_bytes:
        return Response(content=thumb_bytes, media_type="image/webp")

    with open(full_path, "rb") as f:
        return Response(content=f.read(), media_type=mime_for_path(full_path))
