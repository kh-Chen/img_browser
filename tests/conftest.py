"""测试夹具：临时图片目录，并覆盖 allowed_root。"""
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def write_png(path: Path, size=(12, 8), color=(200, 40, 40)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


@pytest.fixture
def image_root(tmp_path, monkeypatch):
    root = tmp_path / "images"
    root.mkdir()

    def fake_config():
        return {
            "server": {"host": "127.0.0.1", "port": 60007},
            "app": {
                "allowed_root": str(root),
                "thumbnail_size": 1080,
                "viewer_size": 1920,
                "path_prefix": "",
            },
            "scan": {"extensions": [".jpg", ".jpeg", ".png", ".webp", ".svg", ".gif"]},
        }

    for module_name in (
        "server.config",
        "server.routes.images",
        "server.services.scanner",
        "server.services.groups",
        "server.services.thumbnail",
        "server.utils.image_path",
    ):
        monkeypatch.setattr(module_name + ".load_config", fake_config, raising=False)

    # 各模块在导入时绑定了 load_config 名称，需要逐个覆盖
    import server.config as config_mod
    import server.routes.images as images_mod
    import server.services.groups as groups_mod
    import server.services.scanner as scanner_mod
    import server.services.thumbnail as thumbnail_mod
    import server.utils.image_path as image_path_mod

    for mod in (
        config_mod,
        images_mod,
        groups_mod,
        scanner_mod,
        thumbnail_mod,
        image_path_mod,
    ):
        monkeypatch.setattr(mod, "load_config", fake_config)

    return root


@pytest.fixture
def client(image_root):
    from fastapi.testclient import TestClient
    from server.main import app

    app.state.base_dir = None
    app.state.random_mode = True
    app.state.image_cache = None
    app.state.select_generation = 0
    with TestClient(app) as test_client:
        yield test_client
