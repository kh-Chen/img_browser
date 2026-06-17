"""
路径安全工具模块
防止路径遍历攻击
"""
from pathlib import Path


def is_subpath(child: str, parent: str) -> bool:
    """
    检查 child 是否是 parent 的子路径

    Args:
        child: 待检查的子路径
        parent: 父路径

    Returns:
        child 是否在 parent 下
    """
    try:
        Path(child).resolve().relative_to(Path(parent).resolve())
        return True
    except ValueError:
        return False
