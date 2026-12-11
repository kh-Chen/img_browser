"""
缩略图动态生成模块（纯内存，不落盘）
"""
import io
import os

from PIL import Image, ImageOps

from server.config import load_config
from server.utils.mime import mime_for_path

# 胶片条专用缩略图最长边（显示 56px，2x 屏）
FILMSTRIP_THUMB_SIZE = 128

# 瀑布流布局 max-width: 800px；客户端未传展示宽度时按 2x 屏估算
WATERFALL_LAYOUT_MAX_CSS = 800
WATERFALL_FALLBACK_DPR = 2

# 生成结果：(bytes, orig_width, orig_height, file_size, media_type)
ThumbResult = tuple[bytes | None, int, int, int, str]


def _prepare_image(img: Image.Image) -> Image.Image:
    if img.mode not in ("RGB", "RGBA"):
        if img.mode == "P":
            return img.convert("RGBA")
        return img.convert("RGB")
    return img


def _encode_webp(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=80)
    return buf.getvalue()


def _read_original(src_path: str) -> bytes:
    with open(src_path, "rb") as f:
        return f.read()


def _resize_to_box(img: Image.Image, max_edge: int) -> Image.Image:
    img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    return img


def _resize_to_display_width(
    img: Image.Image, display_width: int, max_edge: int
) -> Image.Image:
    """按展示宽度缩小；最长边仍不超过 thumbnail_size。不放大。"""
    width, height = img.size
    scale = 1.0
    if width > display_width:
        scale = display_width / float(width)
    longest = max(width, height) * scale
    if longest > max_edge:
        scale *= max_edge / float(longest)
    if scale < 1.0:
        new_w = max(1, int(round(width * scale)))
        new_h = max(1, int(round(height * scale)))
        return img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    return img


def _fits_box(width: int, height: int, max_edge: int) -> bool:
    return width <= max_edge and height <= max_edge


def _fits_waterfall(width: int, height: int, display_width: int, max_edge: int) -> bool:
    """原图已不超过展示宽度，且最长边不超过配置上限时，无需再缩放。"""
    return width <= display_width and max(width, height) <= max_edge


def waterfall_display_width(requested_width: int | None) -> tuple[int, int]:
    """
    返回 (展示宽度, 配置最长边上限)。
    展示宽度 = min(thumbnail_size, 客户端宽度)；未传时用布局宽度估算，且不超过 thumbnail_size。
    """
    config = load_config()
    max_edge = max(1, int(config["app"]["thumbnail_size"]))
    if requested_width is None or requested_width <= 0:
        estimated = WATERFALL_LAYOUT_MAX_CSS * WATERFALL_FALLBACK_DPR
        display_width = min(max_edge, estimated)
    else:
        display_width = min(max_edge, int(requested_width))
    return max(1, display_width), max_edge


def _generate_thumbnail_bytes(
    src_path: str,
    thumb_size: int,
    *,
    display_width: int | None = None,
    max_edge: int | None = None,
) -> ThumbResult:
    """
    生成缩略图。原图尺寸已不超过目标时直接返回原文件字节，避免重编码或放大。
    display_width 有值时按瀑布流展示宽度适配。
    """
    try:
        file_size = os.path.getsize(src_path)
    except OSError:
        file_size = 0

    original_mime = mime_for_path(src_path)

    try:
        with Image.open(src_path) as src:
            img = ImageOps.exif_transpose(src)
            width, height = img.size

            if display_width is not None:
                edge_cap = max_edge if max_edge is not None else thumb_size
                already_fits = _fits_waterfall(width, height, display_width, edge_cap)
            else:
                already_fits = _fits_box(width, height, thumb_size)

            if already_fits:
                return _read_original(src_path), width, height, file_size, original_mime

            img = _prepare_image(img)
            if display_width is not None:
                edge_cap = max_edge if max_edge is not None else thumb_size
                img = _resize_to_display_width(img, display_width, edge_cap)
            else:
                img = _resize_to_box(img, thumb_size)

            return _encode_webp(img), width, height, file_size, "image/webp"
    except Exception:
        return None, 0, 0, file_size, original_mime


def generate_thumbnail(
    src_path: str, requested_width: int | None = None
) -> ThumbResult:
    """瀑布流缩略图。尺寸受 config thumbnail_size 与客户端展示宽度共同钳制。"""
    display_width, max_edge = waterfall_display_width(requested_width)
    return _generate_thumbnail_bytes(
        src_path,
        display_width,
        display_width=display_width,
        max_edge=max_edge,
    )


def generate_filmstrip_thumbnail(src_path: str) -> tuple[bytes | None, str]:
    """胶片条缩略图（固定尺寸）。原图已足够小时返回原字节。"""
    thumb_bytes, _, _, _, media_type = _generate_thumbnail_bytes(
        src_path, FILMSTRIP_THUMB_SIZE
    )
    return thumb_bytes, media_type


def generate_viewer_thumbnail(src_path: str) -> tuple[bytes | None, str]:
    """查看器预览图。原图最长边已不超过 viewer_size 时返回原字节。"""
    config = load_config()
    viewer_size = int(config.get("app", {}).get("viewer_size", 1920))
    thumb_bytes, _, _, _, media_type = _generate_thumbnail_bytes(src_path, viewer_size)
    return thumb_bytes, media_type
