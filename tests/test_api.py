"""分页墓碑、请求体校验、符号链接删除与深度限制。"""
import os

from tests.conftest import write_png

from server.services.scanner import encode_path


def _select(client, path, **extra):
    body = {"path": str(path), "random": False, "offset": 0, "limit": 100}
    body.update(extra)
    return client.post("/api/select", json=body)


def test_invalid_json_body_returns_400(client):
    res = client.post(
        "/api/select",
        content=b"not-json",
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 400

    res = client.post("/api/select", json=["not", "an", "object"])
    assert res.status_code == 400


def test_delete_keeps_tombstone_and_stable_pagination(client, image_root):
    album = image_root / "album"
    for i in range(120):
        write_png(album / f"img_{i:03d}.png", color=(i % 255, 20, 40))

    selected = _select(client, album, limit=100)
    assert selected.status_code == 200
    payload = selected.json()
    assert payload["total"] == 120
    first_ids = [item["id"] for item in payload["images"]]
    assert len(first_ids) == 100

    page1 = client.get("/api/images", params={"offset": 100, "limit": 100, "random": False})
    assert page1.status_code == 200
    later_ids = [item["id"] for item in page1.json()["images"]]
    assert later_ids[0] == encode_path("img_100.png")

    delete_id = encode_path("img_005.png")
    deleted = client.delete(f"/api/images/{delete_id}")
    assert deleted.status_code == 200
    assert not (album / "img_005.png").exists()

    page1_after = client.get("/api/images", params={"offset": 100, "limit": 100, "random": False})
    body = page1_after.json()
    assert body["total"] == 120
    assert [item["id"] for item in body["images"]] == later_ids
    assert body["images"][0]["id"] == encode_path("img_100.png")

    page0 = client.get("/api/images", params={"offset": 0, "limit": 100, "random": False})
    items = page0.json()["images"]
    assert len(items) == 100
    assert items[5]["id"] == delete_id
    assert items[5]["deleted"] is True
    assert items[6]["id"] == encode_path("img_006.png")
    assert items[6]["deleted"] is False

    # 连续删除后后续页仍对齐
    assert client.delete(f"/api/images/{encode_path('img_006.png')}").status_code == 200
    page1_again = client.get("/api/images", params={"offset": 100, "limit": 20, "random": False})
    assert page1_again.json()["images"][0]["id"] == encode_path("img_100.png")
    assert page1_again.json()["total"] == 120


def test_delete_symlink_removes_link_not_target(client, image_root):
    album = image_root / "links"
    album.mkdir()
    target = album / "real.png"
    write_png(target)
    link = album / "alias.png"
    try:
        os.symlink(target.name, link)
    except (OSError, NotImplementedError):
        import pytest
        pytest.skip("当前环境不支持符号链接")

    selected = _select(client, album)
    assert selected.status_code == 200
    ids = {item["filename"]: item["id"] for item in selected.json()["images"]}
    assert "alias.png" in ids

    res = client.delete(f"/api/images/{ids['alias.png']}")
    assert res.status_code == 200
    assert not link.exists()
    assert not link.is_symlink()
    assert target.exists()
    assert target.is_file()


def test_files_deeper_than_scan_depth_are_not_readable(client, image_root):
    album = image_root / "deep"
    write_png(album / "ok.png")
    deep = album / "a" / "b" / "c" / "hidden.png"
    write_png(deep)

    assert _select(client, album).status_code == 200
    hidden_id = encode_path("a/b/c/hidden.png")
    res = client.get(f"/api/original/{hidden_id}")
    assert res.status_code == 404

    ok = client.get(f"/api/original/{encode_path('ok.png')}")
    assert ok.status_code == 200


def test_delete_error_detail_does_not_echo_oserror(client, image_root, monkeypatch):
    album = image_root / "err"
    write_png(album / "keep.png")
    assert _select(client, album).status_code == 200

    def boom(_path):
        raise OSError("secret path /tmp/hidden")

    monkeypatch.setattr(os, "remove", boom)
    res = client.delete(f"/api/images/{encode_path('keep.png')}")
    assert res.status_code == 500
    assert res.json()["detail"] == "删除失败"
    assert "secret" not in res.text


def test_thumbnail_passthrough_and_missing_fallback_is_not_500(client, image_root):
    album = image_root / "thumbs"
    write_png(album / "small.png", size=(16, 10))
    assert _select(client, album).status_code == 200
    image_id = encode_path("small.png")

    thumb = client.get(f"/api/thumbnail/{image_id}", params={"w": 400})
    assert thumb.status_code == 200
    assert thumb.headers["content-type"].startswith("image/")
    assert thumb.headers.get("X-Image-Width") == "16"
    assert thumb.content[:8] == b"\x89PNG\r\n\x1a\n"

    (album / "small.png").unlink()
    missing = client.get(f"/api/thumbnail/{image_id}")
    assert missing.status_code == 404
