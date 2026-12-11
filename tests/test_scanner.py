"""扫描深度与自然排序。"""
from tests.conftest import write_png

from server.services.groups import find_group_members
from server.services.scanner import natural_sort_key, scan_images, sort_images_by_filename


def test_natural_sort_orders_ascii_numbers():
    names = ["img10.jpg", "img2.jpg", "img1.jpg"]
    ordered = sorted(names, key=natural_sort_key)
    assert ordered == ["img1.jpg", "img2.jpg", "img10.jpg"]


def test_natural_sort_key_accepts_unicode_digits():
    # ① 与 ² 的 isdigit() 为真，但不能交给 int()
    for name in ("①1.jpg", "²1.jpg", "１2.jpg", "photo①.png"):
        key = natural_sort_key(name)
        assert isinstance(key, list)
        assert key

    names = ["①1.jpg", "img2.jpg", "²9.jpg", "img10.jpg"]
    ordered = sorted(names, key=natural_sort_key)
    assert set(ordered) == set(names)


def test_natural_sort_mixed_numeric_and_text_parts_do_not_crash():
    names = ["a1.jpg", "ab.jpg", "①x.jpg", "a2.jpg"]
    ordered = sorted(names, key=natural_sort_key)
    assert set(ordered) == set(names)


def test_scan_images_stops_at_depth_three(image_root):
    write_png(image_root / "root.png")
    write_png(image_root / "d1" / "one.png")
    write_png(image_root / "d1" / "d2" / "two.png")
    write_png(image_root / "d1" / "d2" / "d3" / "too-deep.png")
    (image_root / "skip.svg").write_text("<svg></svg>", encoding="utf-8")
    (image_root / "skip.gif").write_bytes(b"GIF89a")

    found = {item["rel_path"].replace("\\", "/") for item in scan_images(str(image_root))}
    assert "root.png" in found
    assert "d1/one.png" in found
    assert "d1/d2/two.png" in found
    assert "d1/d2/d3/too-deep.png" not in found
    assert "skip.svg" not in found
    assert "skip.gif" not in found


def test_sequential_sort_survives_unicode_digit_filenames(image_root):
    write_png(image_root / "①1.png")
    write_png(image_root / "img2.png")
    write_png(image_root / "img10.png")
    images = sort_images_by_filename(scan_images(str(image_root)))
    names = [item["filename"] for item in images]
    assert names.index("img2.png") < names.index("img10.png")
    assert "①1.png" in names


def test_group_members_sort_with_unicode_digit_names(image_root):
    write_png(image_root / "set_①1.png")
    write_png(image_root / "set_2.png")
    write_png(image_root / "set_10.png")
    prefix, members = find_group_members(str(image_root), "set_2.png")
    names = [item["filename"] for item in members]
    assert "set_①1.png" in names
    assert names.index("set_2.png") < names.index("set_10.png")
    assert prefix == "set"
