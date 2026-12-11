"""
原图访问 API 路由
"""
import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from server.utils.image_path import resolve_image_path
from server.utils.mime import mime_for_path

router = APIRouter()


@router.get("/api/original/{image_id}")
async def serve_original(image_id: str, request: Request):
    """提供原始图片"""
    full_path = await asyncio.to_thread(
        resolve_image_path, request.app.state.base_dir, image_id
    )
    return FileResponse(full_path, media_type=mime_for_path(full_path))
