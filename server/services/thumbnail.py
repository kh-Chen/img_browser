"""
缩略图动态生成模块（纯内存，不落盘）
"""
import io
import os

from PIL import Image, ImageOps

from server.config import load_config

# 胶片条专用缩略图最长边（显示 56px，2x 屏）
FILMSTRIP_THUMB_SIZE = 128


def _generate_thumbnail_bytes(
    src_path: str, thumb_size: int
) -> tuple[bytes | None, int, int, int]:
    """生成指定最长边的 WebP 缩略图，返回 (webp_bytes, orig_width, orig_height, file_size)"""
    try:
        file_size = os.path.getsize(src_path)
    except OSError:
        file_size = 0

    try:
        with Image.open(src_path) as img:
            img = ImageOps.exif_transpose(img)
            width, height = img.size

            if img.mode not in ("RGB", "RGBA"):
                if img.mode == "P":
                    img = img.convert("RGBA")
                else:
                    img = img.convert("RGB")

            img.thumbnail((thumb_size, thumb_size), Image.Resampling.LANCZOS)

            buf = io.BytesIO()
            img.save(buf, "WEBP", quality=80)
            return buf.getvalue(), width, height, file_size
    except Exception:
        return None, 0, 0, file_size


def generate_thumbnail(src_path: str) -> tuple[bytes | None, int, int, int]:
    """瀑布流缩略图（尺寸来自 config.toml）"""
    config = load_config()
    return _generate_thumbnail_bytes(src_path, config["app"]["thumbnail_size"])


def generate_filmstrip_thumbnail(src_path: str) -> bytes | None:
    """胶片条缩略图（固定尺寸，不含元数据需求）"""
    thumb_bytes, _, _, _ = _generate_thumbnail_bytes(src_path, FILMSTRIP_THUMB_SIZE)
    return thumb_bytes


def generate_viewer_thumbnail(src_path: str) -> bytes | None:
    """查看器预览图（全屏浏览；放大时再请求原图）"""
    config = load_config()
    viewer_size = int(config.get("app", {}).get("viewer_size", 1920))
    thumb_bytes, _, _, _ = _generate_thumbnail_bytes(src_path, viewer_size)
    return thumb_bytes
