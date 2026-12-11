"""在已选目录内解析图片 ID 为绝对路径"""
import os

from fastapi import HTTPException

from server.config import load_config
from server.services.scanner import decode_path
from server.utils.mime import allowed_scan_extensions, is_allowed_image_path
from server.utils.path import is_subpath


def resolve_image_path(base_dir: str | None, image_id: str) -> str:
    """将 base64url 图片 ID 解析为 base_dir 下的绝对路径，并做安全校验。"""
    if not base_dir:
        raise HTTPException(status_code=400, detail="尚未选择目录")

    try:
        rel_path = decode_path(image_id)
    except Exception:
        raise HTTPException(status_code=400, detail="无效的图片 ID")

    full_path = os.path.join(base_dir, rel_path)

    if not is_subpath(full_path, base_dir):
        raise HTTPException(status_code=403, detail="路径不在允许范围内")

    config = load_config()
    allowed = allowed_scan_extensions(config.get("scan", {}).get("extensions", []))
    if not is_allowed_image_path(rel_path, allowed):
        raise HTTPException(status_code=404, detail="文件不存在")

    if not os.path.isfile(full_path):
        raise HTTPException(status_code=404, detail="文件不存在")

    return full_path
