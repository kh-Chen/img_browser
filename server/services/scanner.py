"""
图片扫描模块
扫描指定目录下的所有图片文件
"""
import base64
import os
import re
import sys

from server.config import load_config
from server.utils.mime import allowed_scan_extensions

# Unix 系统敏感目录（绝对路径）
_UNIX_BLOCKED_DIRS = {
    "/bin", "/sbin", "/usr/bin", "/usr/sbin",
    "/lib", "/lib32", "/lib64", "/usr/lib", "/usr/lib32", "/usr/lib64",
    "/etc", "/proc", "/sys", "/dev",
    "/boot", "/lost+found",
    "/run", "/snap",
}

# Windows 系统敏感目录名（不区分大小写匹配目录名）
_WIN_BLOCKED_NAMES = {
    "windows", "system32", "syswow64",
    "programdata", "recovery",
    "$recycle.bin", "$windows.~bt", "$windows.~ws",
    "system volume information",
}

# 仅按 ASCII 数字切分。Unicode 数字（如 ①、²、全角数字）保持为文本，避免 int() 失败。
_NATURAL_SPLIT = re.compile(r"([0-9]+)")

# 扫描深度语义：选中目录为第 1 层，最多再向下 2 层子目录（合计最多 3 层）。
# 例：base/a.jpg、base/d1/b.jpg、base/d1/d2/c.jpg 会收录；base/d1/d2/d3/d.jpg 不会。
MAX_SCAN_DEPTH = 3


def _dir_depth(root: str, base: str) -> int:
    """相对 base 的目录层数：base 本身为 1，每多一层子目录 +1。"""
    rel = os.path.relpath(root, base)
    if rel in (".", ""):
        return 1
    return 1 + rel.count(os.sep) + (0 if rel.endswith(os.sep) else 1)


def natural_sort_key(text: str) -> list:
    """
    自然排序键：img2 < img10。
    仅把 ASCII 数字转成整数；其余片段按文本比较。
    每段使用 (类型, 数值, 文本)，避免数字与字符串直接比较触发 TypeError。
    """
    key = []
    for part in _NATURAL_SPLIT.split(text or ""):
        if part.isascii() and part.isdigit():
            key.append((0, int(part), ""))
        else:
            key.append((1, 0, part.lower()))
    return key


def sort_images_by_filename(images: list[dict]) -> list[dict]:
    """按文件名自然排序，同名文件再按相对路径排序"""
    return sorted(
        images,
        key=lambda img: (natural_sort_key(img["filename"]), img["rel_path"].lower()),
    )


def _is_blocked_dir(path: str) -> bool:
    """判断目录是否为系统敏感目录，应屏蔽展示"""
    resolved = os.path.normpath(path).lower()

    if sys.platform != "win32":
        # Unix: 按绝对路径精确匹配
        return resolved in _UNIX_BLOCKED_DIRS

    # Windows: 按目录名匹配
    name = os.path.basename(resolved)
    return name in _WIN_BLOCKED_NAMES


def scan_images(directory: str) -> list[dict]:
    """扫描目录下的所有图片文件"""
    config = load_config()
    extensions = allowed_scan_extensions(config["scan"]["extensions"])
    images = []

    if not os.path.isdir(directory):
        return images

    for root, dirs, files in os.walk(directory):
        depth = _dir_depth(root, directory)
        # 跳过系统敏感目录，不递归进入
        dirs[:] = sorted(d for d in dirs if not _is_blocked_dir(os.path.join(root, d)))
        # 已达最大深度时不再进入更深层子目录
        if depth >= MAX_SCAN_DEPTH:
            dirs.clear()

        for filename in sorted(files):
            ext = os.path.splitext(filename)[1].lower()
            if ext in extensions:
                filepath = os.path.join(root, filename)
                try:
                    rel_path = os.path.relpath(filepath, directory)
                    images.append({
                        "id": encode_path(rel_path),
                        "filename": filename,
                        "rel_path": rel_path,
                    })
                except (OSError, PermissionError):
                    continue

    return images


def encode_path(rel_path: str) -> str:
    """将相对路径编码为安全的 ID（base64url 编码）"""
    return base64.urlsafe_b64encode(rel_path.encode("utf-8")).decode("ascii")


def decode_path(image_id: str) -> str:
    """将 ID 解码回相对路径"""
    return base64.urlsafe_b64decode(image_id.encode("ascii")).decode("utf-8")


def list_subdirectories(directory: str) -> list[dict]:
    """列出目录下的直接子目录"""
    if not os.path.isdir(directory):
        return []

    result = []
    try:
        entries = sorted(os.listdir(directory))
    except PermissionError:
        return []

    for entry in entries:
        full_path = os.path.join(directory, entry)
        if os.path.isdir(full_path) and not _is_blocked_dir(full_path):
            result.append({
                "name": entry,
                "path": full_path,
            })

    return result

