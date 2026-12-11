"""图片扩展名与 MIME 类型映射"""

import os

# 仅常见栅格图；扫描、读取、删除均以此为上限，配置不能重新引入 svg/gif/tiff 等
RASTER_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})

IMAGE_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def normalize_extension(ext: str) -> str:
    value = (ext or "").strip().lower()
    if value and not value.startswith("."):
        value = "." + value
    return value


def allowed_scan_extensions(config_extensions) -> set[str]:
    """配置扩展名与常见栅格集合的交集。"""
    configured = {normalize_extension(ext) for ext in (config_extensions or [])}
    return configured & RASTER_EXTENSIONS


def is_allowed_image_path(path: str, extensions: set[str] | None = None) -> bool:
    ext = os.path.splitext(path)[1].lower()
    allowed = RASTER_EXTENSIONS if extensions is None else extensions
    return ext in allowed


def mime_for_path(path: str, default: str = "application/octet-stream") -> str:
    ext = os.path.splitext(path)[1].lower()
    return IMAGE_MIME_TYPES.get(ext, default)
