"""
同组图片识别 — 同目录下按文件名前缀匹配
"""
import logging
import os
import re

from server.config import load_config
from server.services.scanner import encode_path, natural_sort_key
from server.utils.mime import allowed_scan_extensions

logger = logging.getLogger(__name__)

_TRAILING_PAREN = re.compile(r"\(\d+\)$")
_SUFFIX_SEPARATORS = frozenset("_-. ")


def extract_group_prefix(filename: str) -> str:
    """
    从文件名（无扩展名）末尾逐位向前截断，去掉序号等可变后缀，得到分组前缀。

    例: photo_001.jpg → photo, set-02.png → set, name.001.jpg → name
    """
    stem = os.path.splitext(filename)[0]
    chars = list(stem)

    # 从末尾逐位剥离数字
    while chars and chars[-1].isdigit():
        chars.pop()

    # 从末尾逐位剥离分隔符
    while chars and chars[-1] in _SUFFIX_SEPARATORS:
        chars.pop()

    # 处理末尾 (数字)，如 photo(3)
    if chars and chars[-1] == ")":
        candidate = "".join(chars)
        m = _TRAILING_PAREN.search(candidate)
        if m:
            chars = list(candidate[: m.start()])
            while chars and chars[-1] in _SUFFIX_SEPARATORS:
                chars.pop()

    return "".join(chars)


def find_group_members(base_dir: str, rel_path: str) -> tuple[str, list[dict]]:
    """
    扫描与 rel_path 同目录、同前缀的图片。
    返回 (prefix, members) 其中 members 按 filename 自然排序。
    """
    rel_dir = os.path.dirname(rel_path)
    filename = os.path.basename(rel_path)
    prefix = extract_group_prefix(filename)

    logger.debug(
        "extract prefix: filename=%s stem_prefix=%r",
        filename,
        prefix,
    )

    target_dir = os.path.join(base_dir, rel_dir) if rel_dir else base_dir
    if not os.path.isdir(target_dir):
        return prefix, []

    config = load_config()
    extensions = allowed_scan_extensions(config["scan"]["extensions"])

    members = []
    try:
        entries = os.listdir(target_dir)
    except (OSError, PermissionError):
        return prefix, []

    for entry in entries:
        ext = os.path.splitext(entry)[1].lower()
        if ext not in extensions:
            continue
        if extract_group_prefix(entry) != prefix:
            continue
        full_path = os.path.join(target_dir, entry)
        if not os.path.isfile(full_path):
            continue
        try:
            member_rel = os.path.relpath(full_path, base_dir)
        except (OSError, ValueError):
            continue
        members.append({
            "id": encode_path(member_rel),
            "filename": entry,
            "rel_path": member_rel,
        })

    members.sort(key=lambda m: natural_sort_key(m["filename"]))
    return prefix, members
