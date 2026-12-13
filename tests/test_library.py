"""The pictures: the folder, keeping an upload, sources on the web."""
import io

import pytest

from conftest import add, photo
from ovos_skill_photo_frame import library


def test_scan_finds_pictures_and_albums(folder):
    add(folder, "a.jpg")
    add(folder, "Summer/b.png")
    add(folder, "Summer/deep/c.jpg")          # deeper than an album: left out
    add(folder, ".hidden/d.jpg")
    (folder / "notes.txt").write_text("x")
    found = library.scan(folder)
    assert [p["id"] for p in found] == ["Summer/b.png", "a.jpg"]
    assert library.albums(found) == ["Summer"]


def test_find_album():
    assert library.find_album(["Summer", "Summer_2024"], "show the summer 2024 pictures") == "Summer_2024"
    assert library.find_album(["Summer"], "show the winter pictures") is None


def test_prepare_shrinks_turns_and_strips():
    from PIL import Image
    body, ending, date = library.prepare(photo(4000, 3000), "x.jpeg", size=1280, quality=80)
    img = Image.open(io.BytesIO(body))
    assert ending == ".jpg" and img.size == (1280, 960) and date
    assert not img.getexif()


def test_prepare_keeps_size_zero_as_it_is():
    from PIL import Image
    body, _, _ = library.prepare(photo(2500, 1000), "x.jpg", size=0)
    assert Image.open(io.BytesIO(body)).size == (2500, 1000)


def test_prepare_refuses_what_isnt_a_picture():
    with pytest.raises(ValueError):
        library.prepare(b"hello", "x.txt")
    with pytest.raises(ValueError):
        library.prepare(b"hello", "x.jpg")


def test_strip_jpeg_without_pillow():
    data = photo(100, 80)
    assert b"Exif" in data[:2000]
    stripped = library.strip_jpeg(data)
    assert b"Exif" not in stripped and stripped.endswith(b"\xff\xd9")
    from PIL import Image
    assert Image.open(io.BytesIO(stripped)).size == (100, 80)


def test_prepare_without_pillow(monkeypatch):
    monkeypatch.setattr(library, "_pillow", lambda: (None, None))
    body, ending, date = library.prepare(photo(100, 80), "x.JPG")
    assert ending == ".jpg" and b"Exif" not in body and date is None


def test_save_never_overwrites(folder):
    first = library.save(folder, "", "pic.jpg", photo(50, 50))
    second = library.save(folder, "", "pic.jpg", photo(50, 50))
    assert (first, second) == ("pic.jpg", "pic (2).jpg")
    assert library.save(folder, "../../x", "../../evil.jpg", photo(50, 50)) == "x/evil.jpg"


def test_list_url_json_and_listing_and_picture():
    def get(url):
        if url.endswith(".json"):
            return "application/json", b'{"pictures": ["a.jpg", {"url": "https://cdn.example/b.png"}]}'
        return "text/html", b'<a href="../up/">up</a><a href="c.jpg">c</a><img src="/d.webp">'
    assert library.list_url("https://x.example/p/index.json", get) == [
        "https://x.example/p/a.jpg", "https://cdn.example/b.png"]
    assert library.list_url("https://x.example/p/", get) == ["https://x.example/p/c.jpg", "https://x.example/d.webp"]
    assert library.list_url("https://x.example/one.JPG", get) == ["https://x.example/one.JPG"]


def test_nextcloud_share():
    assert library.nextcloud_share("https://cloud.example/s/AbC123") == (
        "https://cloud.example/public.php/webdav/", "AbC123")
    assert library.nextcloud_share("https://cloud.example/nc/index.php/s/AbC123/") == (
        "https://cloud.example/nc/public.php/webdav/", "AbC123")
    assert library.nextcloud_share("https://cloud.example/pictures/") is None

    def propfind(url, auth):
        assert auth == ("AbC123", "")
        return ("<d:multistatus><d:response><d:href>/public.php/webdav/</d:href></d:response>"
                "<d:response><d:href>/public.php/webdav/Beach%201.jpg</d:href></d:response></d:multistatus>")
    assert library.list_url("https://cloud.example/s/AbC123", None, propfind) == [
        "https://cloud.example/public.php/webdav/Beach%201.jpg"]


def test_batch():
    pictures = [{"bytes": 1_000_000}] * 20
    assert library.batch(pictures, 0) == 6
    assert library.batch([{"bytes": 50_000_000}], 0) == 1
    assert library.batch([{"bytes": 10}] * 20, 15) == 5
