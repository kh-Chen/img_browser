"""
图片浏览 API 路由
"""
import asyncio
import logging
import os
import sys

from fastapi import APIRouter, HTTPException, Query, Request

from server.config import load_config
from server.services.groups import find_group_members
from server.services.scanner import (
    decode_path,
    list_subdirectories,
    scan_images,
    sort_images_by_filename,
)
from server.services.shuffle import shuffle_with_seed
from server.utils.image_path import resolve_image_path
from server.utils.path import is_subpath

router = APIRouter()
logger = logging.getLogger(__name__)

DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 500


def _clamp_pagination(offset: int | None, limit: int | None) -> tuple[int, int]:
    """规范化 offset/limit，限制单页大小。"""
    off = max(0, int(offset or 0))
    lim = DEFAULT_PAGE_LIMIT if limit is None else int(limit)
    lim = max(1, min(lim, MAX_PAGE_LIMIT))
    return off, lim


def _clear_image_cache(request: Request) -> None:
    request.app.state.image_cache = None


def _current_generation(request: Request) -> int:
    return int(getattr(request.app.state, "select_generation", 0) or 0)


def _build_image_list(directory: str, random_mode: bool, seed: str = "") -> list[dict]:
    images = scan_images(directory)
    if random_mode:
        return shuffle_with_seed(images, seed)
    return sort_images_by_filename(images)


def _store_image_cache(
    request: Request,
    directory: str,
    random_mode: bool,
    seed: str,
    images: list[dict],
) -> None:
    request.app.state.image_cache = {
        "directory": directory,
        "random_mode": random_mode,
        "seed": seed or "",
        "images": images,
    }


def _get_cached_images(request: Request, directory: str, random_mode: bool, seed: str) -> list[dict] | None:
    cache = getattr(request.app.state, "image_cache", None)
    if not cache:
        return None
    if cache.get("directory") != directory:
        return None
    if cache.get("random_mode") != random_mode:
        return None
    # 随机模式下仅当请求显式带了不同 seed 时才视为缓存失效
    if random_mode and seed and seed != cache.get("seed", ""):
        return None
    return cache.get("images")


async def _ensure_image_list(
    request: Request, directory: str, random_mode: bool, seed: str = ""
) -> list[dict]:
    cached = _get_cached_images(request, directory, random_mode, seed)
    if cached is not None:
        return cached
    gen = _current_generation(request)
    images = await asyncio.to_thread(_build_image_list, directory, random_mode, seed)
    # 扫描期间若已切换目录，不要用过期结果覆盖新缓存
    if (
        _current_generation(request) == gen
        and getattr(request.app.state, "base_dir", None) == directory
    ):
        cached = _get_cached_images(request, directory, random_mode, seed)
        if cached is not None:
            return cached
        _store_image_cache(request, directory, random_mode, seed, images)
    return images


def _mark_deleted_in_image_cache(request: Request, image_id: str) -> None:
    """删除成功后在缓存中保留墓碑，不收缩列表，后续分页下标保持稳定。"""
    cache = getattr(request.app.state, "image_cache", None)
    if not cache or not cache.get("images"):
        return
    marked = 0
    for img in cache["images"]:
        if img.get("id") == image_id and not img.get("deleted"):
            img["deleted"] = True
            marked += 1
    if marked:
        logger.info(
            "image cache tombstone after delete: id=%s marked=%d total=%d",
            image_id,
            marked,
            len(cache["images"]),
        )


def _paginated_payload(
    directory: str,
    images: list[dict],
    offset: int,
    limit: int,
    random_mode: bool,
) -> dict:
    total = len(images)
    page = []
    for img in images[offset : offset + limit]:
        item = dict(img)
        item["deleted"] = bool(img.get("deleted"))
        page.append(item)
    return {
        "directory": directory,
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(page) < total,
        "images": page,
        "random": random_mode,
    }


async def _read_select_body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="请求体不是有效的 JSON")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    return body


def _parse_select_fields(body: dict) -> tuple[str, bool, str, int, int]:
    directory = body.get("path", "")
    if directory is None:
        directory = ""
    if not isinstance(directory, str):
        raise HTTPException(status_code=400, detail="目录路径无效")

    random_mode = body.get("random", True)
    if not isinstance(random_mode, bool):
        raise HTTPException(status_code=400, detail="random 参数无效")

    seed = body.get("seed", "") or ""
    if not isinstance(seed, str):
        raise HTTPException(status_code=400, detail="seed 参数无效")

    try:
        offset, limit = _clamp_pagination(body.get("offset"), body.get("limit"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="分页参数无效")
    return directory, random_mode, seed, offset, limit


@router.get("/api/roots")
async def list_roots():
    """列出可用的根目录（Windows 盘符 / Unix 根目录）"""
    config = load_config()
    allowed_root = config["app"]["allowed_root"]

    if allowed_root:
        # 配置了 allowed_root，直接返回它作为唯一根
        if await asyncio.to_thread(os.path.isdir, allowed_root):
            return {"roots": [{"name": allowed_root, "path": allowed_root}]}
        return {"roots": []}

    # 未配置 allowed_root，列出系统根目录
    roots = []
    if sys.platform == "win32":
        # Windows: 列出所有盘符
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            drive = letter + ":\\"
            if await asyncio.to_thread(os.path.isdir, drive):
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

    if not await asyncio.to_thread(os.path.isdir, target):
        raise HTTPException(status_code=404, detail="目录不存在")

    parent = None
    if target != allowed_root:
        parent = os.path.dirname(target)

    return {
        "path": target,
        "parent": parent,
        "dirs": await asyncio.to_thread(list_subdirectories, target),
    }


@router.post("/api/select")
async def select_directory(request: Request):
    """选择要浏览的目录：扫描一次并写入缓存，仅返回请求的分页切片。"""
    body = await _read_select_body(request)
    directory, random_mode, seed, offset, limit = _parse_select_fields(body)

    config = load_config()
    allowed_root = config["app"]["allowed_root"]

    if not directory:
        raise HTTPException(status_code=400, detail="未指定目录路径")

    if allowed_root and not is_subpath(directory, allowed_root):
        raise HTTPException(status_code=403, detail="路径不在允许范围内")

    if not await asyncio.to_thread(os.path.isdir, directory):
        raise HTTPException(status_code=404, detail="目录不存在")

    # 重新选择目录：失效旧缓存并重建。世代号防止较慢的旧扫描覆盖新结果。
    gen = _current_generation(request) + 1
    request.app.state.select_generation = gen
    request.app.state.base_dir = directory
    request.app.state.random_mode = random_mode
    _clear_image_cache(request)
    images = await asyncio.to_thread(_build_image_list, directory, random_mode, seed)
    if request.app.state.select_generation == gen:
        _store_image_cache(request, directory, random_mode, seed, images)

    return _paginated_payload(directory, images, offset, limit, random_mode)


@router.get("/api/images")
async def get_images(
    request: Request,
    seed: str = "",
    random: bool | None = None,
    offset: int = Query(0, ge=0),
    limit: int | None = Query(None, ge=1, le=MAX_PAGE_LIMIT),
):
    """获取当前目录的图片列表（分页；优先读 app.state 扫描缓存）。"""
    base_dir = request.app.state.base_dir
    if not base_dir:
        raise HTTPException(status_code=400, detail="尚未选择目录")

    random_mode = random if random is not None else getattr(request.app.state, "random_mode", True)
    off, lim = _clamp_pagination(offset, limit)
    images = await _ensure_image_list(request, base_dir, random_mode, seed or "")

    return _paginated_payload(base_dir, images, off, lim, random_mode)


@router.get("/api/images/{image_id}/group")
async def get_image_group(image_id: str, request: Request):
    """按需扫描同目录下同前缀的图片组"""
    base_dir = request.app.state.base_dir
    if not base_dir:
        raise HTTPException(status_code=400, detail="尚未选择目录")

    await asyncio.to_thread(resolve_image_path, base_dir, image_id)
    try:
        # 用请求 ID 对应的相对路径分组，避免符号链接被解析成目标路径后对不上成员
        rel_path = decode_path(image_id)
    except Exception:
        raise HTTPException(status_code=400, detail="无效的图片 ID")

    prefix, members = await asyncio.to_thread(find_group_members, base_dir, rel_path)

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


def _symlink_parent_inside_base(full_path: str, base_dir: str) -> bool:
    """符号链接自身的父目录解析后仍须位于当前选中目录内。"""
    parent = os.path.dirname(os.path.abspath(full_path))
    parent_real = os.path.realpath(parent)
    return is_subpath(parent_real, os.path.realpath(base_dir))


@router.delete("/api/images/{image_id}")
async def delete_image(image_id: str, request: Request):
    """删除指定图片；仅允许删除当前选中目录（base_dir）下的文件。"""
    base_dir = request.app.state.base_dir
    if not base_dir:
        raise HTTPException(status_code=400, detail="尚未选择目录")

    full_path = await asyncio.to_thread(resolve_image_path, base_dir, image_id)
    # 删除前用真实路径再次校验，确保目标仍在当前选中目录内
    real_path = os.path.realpath(full_path)
    if not is_subpath(real_path, base_dir):
        raise HTTPException(status_code=403, detail="路径不在当前选中目录内")

    try:
        # 符号链接只移除链接本身，避免删掉它指向的目标文件
        if os.path.islink(full_path):
            if not _symlink_parent_inside_base(full_path, base_dir):
                raise HTTPException(status_code=403, detail="路径不在当前选中目录内")
            os.remove(full_path)
        else:
            os.remove(real_path)
        # 保留墓碑槽位，避免后续分页因下标前移而错位
        _mark_deleted_in_image_cache(request, image_id)
        return {"success": True, "message": "删除成功"}
    except HTTPException:
        raise
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="文件不存在")
    except OSError:
        raise HTTPException(status_code=500, detail="删除失败")
