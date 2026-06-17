"""图片扩展名与 MIME 类型映射"""

IMAGE_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
    ".tiff": "image/tiff",
    ".tif": "image/tiff",
    ".svg": "image/svg+xml",
}


def mime_for_path(path: str, default: str = "application/octet-stream") -> str:
    import os

    ext = os.path.splitext(path)[1].lower()
    return IMAGE_MIME_TYPES.get(ext, default)
