"""
图片浏览 API 路由
"""
import logging
import os
import sys

from fastapi import APIRouter, HTTPException, Request

from server.config import load_config
from server.services.groups import find_group_members
from server.services.scanner import list_subdirectories, scan_images, sort_images_by_filename
from server.services.shuffle import shuffle_with_seed
from server.utils.image_path import resolve_image_path
from server.utils.path import is_subpath

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/api/roots")
async def list_roots():
    """列出可用的根目录（Windows 盘符 / Unix 根目录）"""
    config = load_config()
    allowed_root = config["app"]["allowed_root"]

    if allowed_root:
        # 配置了 allowed_root，直接返回它作为唯一根
        if os.path.isdir(allowed_root):
            return {"roots": [{"name": allowed_root, "path": allowed_root}]}
        return {"roots": []}

    # 未配置 allowed_root，列出系统根目录
    roots = []
    if sys.platform == "win32":
        # Windows: 列出所有盘符
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            drive = letter + ":\\"
            if os.path.isdir(drive):
                roots.append({"name": drive, "path": drive})
    else:
        # Unix: 返回根目录
        roots.append({"name": "/", "path": "/"})

    return {"roots": roots}


@router.get("/api/dirs")
async def list_dirs(path: str = ""):
    """列出指定路径下的子目录"""
    config = load_config()
    allowed_root = config["app"]["allowed_root"]
    target = path if path else allowed_root

    if not target:
        raise HTTPException(status_code=400, detail="未指定路径，且未配置 allowed_root")

    if allowed_root and not is_subpath(target, allowed_root):
        raise HTTPException(status_code=403, detail="路径不在允许范围内")

    if not os.path.isdir(target):
        raise HTTPException(status_code=404, detail="目录不存在")

    return {
        "path": target,
        "parent": os.path.dirname(target) if target != allowed_root else None,
        "dirs": list_subdirectories(target),
    }


@router.post("/api/select")
async def select_directory(request: Request):
    """选择要浏览的目录"""
    body = await request.json()
    directory = body.get("path", "")

    config = load_config()
    allowed_root = config["app"]["allowed_root"]

    if not directory:
        raise HTTPException(status_code=400, detail="未指定目录路径")

    if allowed_root and not is_subpath(directory, allowed_root):
        raise HTTPException(status_code=403, detail="路径不在允许范围内")

    if not os.path.isdir(directory):
        raise HTTPException(status_code=404, detail="目录不存在")

    random_mode = body.get("random", True)
    request.app.state.base_dir = directory
    request.app.state.random_mode = random_mode
    images = scan_images(directory)
    result = shuffle_with_seed(images) if random_mode else sort_images_by_filename(images)

    return {"directory": directory, "total": len(result), "images": result, "random": random_mode}


@router.get("/api/images")
async def get_images(request: Request, seed: str = "", random: bool | None = None):
    """获取当前目录的图片列表"""
    base_dir = request.app.state.base_dir
    if not base_dir:
        raise HTTPException(status_code=400, detail="尚未选择目录")

    random_mode = random if random is not None else getattr(request.app.state, "random_mode", True)
    images = scan_images(base_dir)
    result = shuffle_with_seed(images, seed) if random_mode else sort_images_by_filename(images)

    return {"directory": base_dir, "total": len(result), "images": result, "random": random_mode}


@router.get("/api/images/{image_id}/group")
async def get_image_group(image_id: str, request: Request):
    """按需扫描同目录下同前缀的图片组"""
    base_dir = request.app.state.base_dir
    if not base_dir:
        raise HTTPException(status_code=400, detail="尚未选择目录")

    full_path = resolve_image_path(base_dir, image_id)
    rel_path = os.path.relpath(full_path, base_dir)

    prefix, members = find_group_members(base_dir, rel_path)

    current_index = 0
    for i, member in enumerate(members):
        if member["id"] == image_id:
            current_index = i
            break

    logger.info(
        "group scan: rel_path=%s prefix=%r total=%d current_index=%d members=%s",
        rel_path,
        prefix,
        len(members),
        current_index,
        [m["filename"] for m in members],
    )

    return {
        "prefix": prefix,
        "members": members,
        "total": len(members),
        "current_index": current_index,
    }


@router.delete("/api/images/{image_id}")
async def delete_image(image_id: str, request: Request):
    """删除指定图片；仅允许删除当前选中目录（base_dir）下的文件。"""
    base_dir = request.app.state.base_dir
    if not base_dir:
        raise HTTPException(status_code=400, detail="尚未选择目录")

    full_path = resolve_image_path(base_dir, image_id)
    # 删除前用真实路径再次校验，确保目标仍在当前选中目录内
    real_path = os.path.realpath(full_path)
    if not is_subpath(real_path, base_dir):
        raise HTTPException(status_code=403, detail="路径不在当前选中目录内")

    try:
        os.remove(real_path)
        return {"success": True, "message": "删除成功"}
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"删除失败: {str(e)}")
