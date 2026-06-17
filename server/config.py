"""
配置文件加载模块
从 config.toml 读取配置，不读取环境变量
"""
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


def load_config() -> dict:
    """加载 config.toml 配置文件"""
    project_root = Path(__file__).parent.parent.absolute()
    config_path = project_root / "config.toml"

    if not config_path.exists():
        raise FileNotFoundError(f"配置文件不存在: {config_path}")

    with open(config_path, "rb") as f:
        config = tomllib.load(f)

    return config
