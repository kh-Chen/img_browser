"""路径编码与子路径判断。"""
from server.services.scanner import decode_path, encode_path
from server.utils.image_path import rel_path_within_scan_depth
from server.utils.path import is_subpath


def test_encode_path_roundtrip_keeps_special_characters():
    rel = "相册/子目录/图 1+2.jpg"
    encoded = encode_path(rel)
    assert "/" not in encoded
    assert decode_path(encoded) == rel


def test_encode_path_is_url_safe():
    encoded = encode_path("a/b?c#d.png")
    assert all(ch.isalnum() or ch in "-_" or ch == "=" for ch in encoded)


def test_is_subpath_accepts_nested_and_rejects_escape(tmp_path):
    parent = tmp_path / "root"
    child = parent / "sub" / "a.jpg"
    parent.mkdir()
    (parent / "sub").mkdir()
    child.write_bytes(b"x")
    outside = tmp_path / "other" / "a.jpg"
    outside.parent.mkdir()
    outside.write_bytes(b"x")

    assert is_subpath(str(child), str(parent)) is True
    assert is_subpath(str(parent), str(parent)) is True
    assert is_subpath(str(outside), str(parent)) is False
    assert is_subpath(str(parent / ".." / "other" / "a.jpg"), str(parent)) is False


def test_scan_depth_allows_three_levels_and_rejects_deeper():
    assert rel_path_within_scan_depth("a.jpg") is True
    assert rel_path_within_scan_depth("d1/b.jpg") is True
    assert rel_path_within_scan_depth("d1/d2/c.jpg") is True
    assert rel_path_within_scan_depth("d1/d2/d3/d.jpg") is False
    assert rel_path_within_scan_depth("../secret.jpg") is False
    assert rel_path_within_scan_depth("d1/../../outside.jpg") is False
