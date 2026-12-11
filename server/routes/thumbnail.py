"""
缩略图 API 路由（动态生成，不缓存到磁盘）
元数据通过响应头返回：X-Image-Width, X-Image-Height, X-Image-Size
"""
import asyncio
import os

from fastapi import APIRouter, HTTPException, Query, Request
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

# 客户端展示宽度上限，避免异常大的请求值
_MAX_REQUESTED_WIDTH = 8192


async def _run_pillow(fn, *args):
    """在线程池中运行 Pillow 同步函数，并用信号量限制并发。"""
    async with _pillow_sem:
        return await asyncio.to_thread(fn, *args)


def _read_file_bytes(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


async def _fallback_original(full_path: str) -> bytes:
    """生成失败时读取原文件。放到线程中执行，文件消失时返回 404。"""
    try:
        return await asyncio.to_thread(_read_file_bytes, full_path)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="文件不存在")
    except OSError:
        raise HTTPException(status_code=404, detail="文件不存在")


async def _resolve(request: Request, image_id: str) -> str:
    return await asyncio.to_thread(
        resolve_image_path, request.app.state.base_dir, image_id
    )


def _requested_display_width(w: int | None, header_value: str | None) -> int | None:
    """优先使用查询参数 w，其次 X-Display-Width。非法值视为未提供。"""
    raw = w
    if raw is None and header_value:
        try:
            raw = int(header_value)
        except (TypeError, ValueError):
            raw = None
    if raw is None:
        return None
    if raw <= 0:
        return None
    return min(int(raw), _MAX_REQUESTED_WIDTH)


@router.get("/api/thumbnail/{image_id}")
async def serve_thumbnail(
    image_id: str,
    request: Request,
    w: int | None = Query(None, ge=1, le=_MAX_REQUESTED_WIDTH),
):
    """瀑布流缩略图，响应头附带原图元数据。w 为展示宽度（设备像素）。"""
    full_path = await _resolve(request, image_id)
    requested = _requested_display_width(w, request.headers.get("x-display-width"))

    thumb_bytes, width, height, file_size, media_type = await _run_pillow(
        generate_thumbnail, full_path, requested
    )

    headers = {
        "X-Image-Width": str(width),
        "X-Image-Height": str(height),
        "X-Image-Size": str(file_size),
    }

    if thumb_bytes:
        return Response(
            content=thumb_bytes,
            media_type=media_type or "image/webp",
            headers=headers,
        )

    return Response(
        content=await _fallback_original(full_path),
        media_type=mime_for_path(full_path),
        headers=headers,
    )


_VIEWER_CACHE = "private, max-age=86400"


@router.get("/api/viewer/{image_id}")
async def serve_viewer(image_id: str, request: Request):
    """查看器预览图（WebP，最长边由 config viewer_size 控制）"""
    full_path = await _resolve(request, image_id)

    thumb_bytes, media_type = await _run_pillow(generate_viewer_thumbnail, full_path)
    if thumb_bytes:
        return Response(
            content=thumb_bytes,
            media_type=media_type or "image/webp",
            headers={"Cache-Control": _VIEWER_CACHE},
        )

    return Response(
        content=await _fallback_original(full_path),
        media_type=mime_for_path(full_path),
        headers={"Cache-Control": _VIEWER_CACHE},
    )


@router.get("/api/filmstrip/{image_id}")
async def serve_filmstrip(image_id: str, request: Request):
    """胶片条专用缩略图（固定 128px，无元数据头）"""
    full_path = await _resolve(request, image_id)

    thumb_bytes, media_type = await _run_pillow(generate_filmstrip_thumbnail, full_path)
    if thumb_bytes:
        return Response(content=thumb_bytes, media_type=media_type or "image/webp")

    return Response(
        content=await _fallback_original(full_path),
        media_type=mime_for_path(full_path),
    )
