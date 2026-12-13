# Copyright 2026 emkay-voice
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The pictures: a folder (its sub-folders are albums) and the pictures
fetched from web addresses, kept in a cache so the frame works offline.

A picture is a dict: {"id", "name", "album", "path" or "url", "date", "bytes"}.
"id" is the path relative to the folder ("summer/beach.jpg"), or "web/<hash>"
for one from the web.
"""
import base64
import datetime
import hashlib
import html.parser
import io
import json
import os
import re
import struct
import urllib.parse
from pathlib import Path

#: the endings the frame shows
ENDINGS = (".jpg", ".jpeg", ".png", ".webp", ".gif")
TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
         ".webp": "image/webp", ".gif": "image/gif"}
#: a picture larger than this is never embedded in the page (it would make the
#: page too heavy); it is shown from its address if it has one
MAX_EMBED = 8 * 1024 * 1024

def _pillow():
    """(Image, ImageOps) from Pillow – shrink, turn, strip, read dates – or
    (None, None): then pictures are kept as they come, only stripped of their
    metadata (JPEG). Imported when a picture is prepared, not when the skill
    loads: in Emkay in the browser Pillow is a package fetched the first time
    it is imported, which can't be done while Emkay starts (#2)."""
    try:
        from PIL import Image, ImageOps
        return Image, ImageOps
    except ImportError:
        return None, None


# -- the folder ------------------------------------------------------------------

def safe_name(name):
    """A bare, harmless file or album name."""
    name = os.path.basename((name or "").replace("\\", "/")).strip()
    name = re.sub(r"[^\w .()+-]", "_", name).strip(". ")
    return name[:120]


def scan(folder):
    """Every picture in the folder and one level of sub-folders (the albums)."""
    folder = Path(folder)
    found = []
    if not folder.is_dir():
        return found
    for path in sorted(folder.rglob("*")):
        if path.suffix.lower() not in ENDINGS or not path.is_file():
            continue
        rel = path.relative_to(folder)
        if len(rel.parts) > 2 or any(p.startswith(".") for p in rel.parts):
            continue
        stat = path.stat()
        found.append({"id": rel.as_posix(), "name": path.stem,
                      "album": rel.parts[0] if len(rel.parts) == 2 else "",
                      "path": str(path), "date": stat.st_mtime, "bytes": stat.st_size})
    return found


def albums(pictures):
    return sorted({p["album"] for p in pictures if p["album"]}, key=str.lower)


def find_album(names, utterance):
    """The album an utterance names (the longest name in it wins), or None."""
    text = (utterance or "").lower()
    hits = [n for n in names if n.lower() in text or n.lower().replace("_", " ") in text]
    return max(hits, key=len) if hits else None


def order(pictures, how, shuffle):
    pictures = list(pictures)
    if how == "date":
        pictures.sort(key=lambda p: p.get("date") or 0)
    elif how == "name":
        pictures.sort(key=lambda p: (p["album"].lower(), p["name"].lower()))
    else:
        shuffle(pictures)
    return pictures


def delete(folder, picture_id):
    """Delete a picture from the folder; False if it isn't there."""
    folder = Path(folder).resolve()
    path = (folder / picture_id).resolve()
    if folder not in path.parents or not path.is_file():
        return False
    path.unlink()
    return True


# -- making a picture ready to keep ------------------------------------------------

def prepare(data, name, size=1920, quality=85):
    """A picture as it is kept: made smaller (longest side at most `size`,
    0 for as it is), turned the right way, without location and other
    metadata, compressed. Returns (bytes, ending, date or None).
    Raises ValueError for what isn't a picture we can show."""
    ending = Path(name).suffix.lower()
    if ending not in ENDINGS:
        raise ValueError("format")
    Image, ImageOps = _pillow()
    if Image is None:
        if ending in (".jpg", ".jpeg"):
            return strip_jpeg(data), ".jpg", None
        return data, ending, None
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as e:
        raise ValueError("format") from e
    date = exif_date(img)
    if ending == ".gif":                 # a GIF may move: keep it as it is
        return data, ".gif", date
    img = ImageOps.exif_transpose(img)
    if size and max(img.size) > size:
        img.thumbnail((size, size), Image.LANCZOS)
    out = io.BytesIO()
    if img.mode in ("RGBA", "LA", "P") and ending in (".png", ".webp"):
        img.save(out, "WEBP", quality=quality, method=4)  # keeps the see-through parts
        return out.getvalue(), ".webp", date
    img.convert("RGB").save(out, "JPEG", quality=quality, optimize=True, progressive=True)
    return out.getvalue(), ".jpg", date


def exif_date(img):
    """When the photo was taken, as seconds since 1970, or None."""
    try:
        exif = img.getexif()
        text = exif.get_ifd(0x8769).get(36867) or exif.get(306)   # DateTimeOriginal, DateTime
        return datetime.datetime.strptime(str(text).strip(), "%Y:%m:%d %H:%M:%S").timestamp()
    except Exception:
        return None


def strip_jpeg(data):
    """A JPEG without its APP1-APP15 and comment segments (EXIF with GPS, XMP,
    ICC aside): pure Python, for where Pillow isn't installed."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("format")
    out, i = [b"\xff\xd8"], 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            raise ValueError("format")
        marker = data[i + 1]
        if marker == 0xDA:                       # start of scan: the rest is the picture
            out.append(data[i:])
            return b"".join(out)
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        segment = data[i:i + 2 + length]
        # keep APP0 (JFIF), APP2 (ICC colours) and everything that isn't APPn/COM
        if not (0xE1 <= marker <= 0xEF and marker != 0xE2) and marker != 0xFE:
            out.append(segment)
        i += 2 + length
    raise ValueError("format")


def save(folder, album, name, data, size=1920, quality=85):
    """Keep an uploaded picture in the folder (in an album, if one is named).
    Returns the new picture's id."""
    body, ending, date = prepare(data, name, size, quality)
    target = Path(folder)
    album = safe_name(album)
    if album:
        target = target / album
    target.mkdir(parents=True, exist_ok=True)
    stem = safe_name(Path(name).stem) or "picture"
    path = target / f"{stem}{ending}"
    n = 2
    while path.exists():
        path = target / f"{stem} ({n}){ending}"
        n += 1
    path.write_bytes(body)
    if date:
        os.utime(path, (date, date))
    return path.relative_to(Path(folder)).as_posix()


# -- pictures from the web -----------------------------------------------------------

class _Links(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag in ("a", "img"):
            for key, value in attrs:
                if key in ("href", "src") and value:
                    self.links.append(value)


def is_picture_url(url):
    return urllib.parse.urlsplit(url).path.lower().endswith(ENDINGS)


def nextcloud_share(url):
    """(webdav address, share token) for a public Nextcloud/ownCloud share
    link (https://host/s/<token> or .../index.php/s/<token>), else None."""
    parts = urllib.parse.urlsplit(url)
    m = re.match(r"^(.*?)/(?:index\.php/)?s/([A-Za-z0-9]+)/?$", parts.path)
    if not m:
        return None
    base = urllib.parse.urlunsplit((parts.scheme, parts.netloc, m.group(1) + "/public.php/webdav/", "", ""))
    return base, m.group(2)


PROPFIND = ('<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop>'
            '<d:getcontenttype/></d:prop></d:propfind>')


def list_url(url, get, propfind=None):
    """The picture addresses a source gives: a picture itself, an index.json
    (a list of addresses, or {"pictures": [...]}, each an address or
    {"url": ...}), a web folder's listing, or a Nextcloud public share.
    `get(url)` returns (content type, bytes); `propfind(url, auth)` the
    WebDAV listing as text."""
    if is_picture_url(url):
        return [url]
    share = nextcloud_share(url)
    if share and propfind:
        base, token = share
        text = propfind(base, (token, ""))
        found = re.findall(r"<d:href>([^<]+)</d:href>", text, flags=re.I)
        root = urllib.parse.urlsplit(base)
        return [urllib.parse.urlunsplit((root.scheme, root.netloc, href, "", ""))
                for href in found if is_picture_url(href)]
    kind, body = get(url)
    text = body.decode("utf-8", "replace")
    if "json" in (kind or "") or url.lower().endswith(".json") or text.lstrip()[:1] in "[{":
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if data is not None:
            items = data.get("pictures", []) if isinstance(data, dict) else data
            urls = [i.get("url") if isinstance(i, dict) else i for i in items]
            return [urllib.parse.urljoin(url, u) for u in urls if isinstance(u, str) and u]
    parser = _Links()
    parser.feed(text)
    seen, out = set(), []
    for link in parser.links:
        full = urllib.parse.urljoin(url, link)
        if is_picture_url(full) and full not in seen:
            seen.add(full)
            out.append(full)
    return out


def url_id(url):
    return "web/" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def web_picture(url, cache, auth=None):
    """A picture from the web, as a picture dict; from the cache if it's there."""
    pid = url_id(url)
    cached = next(Path(cache).glob(pid.split("/")[1] + ".*"), None) if Path(cache).is_dir() else None
    name = urllib.parse.unquote(Path(urllib.parse.urlsplit(url).path).stem)
    picture = {"id": pid, "name": name, "album": "", "url": url, "date": None, "bytes": 0}
    if auth:
        picture["auth"] = auth
    if cached:
        picture.update(path=str(cached), date=cached.stat().st_mtime, bytes=cached.stat().st_size)
    return picture


def cache_picture(picture, cache, data, size, quality):
    """Keep a fetched picture in the cache (made smaller and stripped too)."""
    body, ending, date = prepare(data, urllib.parse.urlsplit(picture["url"]).path, size, quality)
    Path(cache).mkdir(parents=True, exist_ok=True)
    path = Path(cache) / (picture["id"].split("/")[1] + ending)
    path.write_bytes(body)
    if date:
        os.utime(path, (date, date))
    picture.update(path=str(path), date=path.stat().st_mtime, bytes=len(body))


def forget_cache(cache, keep_ids):
    """Remove cached pictures a source no longer has."""
    keep = {i.split("/")[1] for i in keep_ids}
    for path in Path(cache).glob("*") if Path(cache).is_dir() else ():
        if path.stem not in keep:
            path.unlink()


# -- the page --------------------------------------------------------------------------

def src(picture):
    """What the page's <img> gets: the picture itself as a data: address when
    it is on the device, else its web address."""
    path = picture.get("path")
    if path and os.path.isfile(path) and os.path.getsize(path) <= MAX_EMBED:
        kind = TYPES.get(Path(path).suffix.lower(), "image/jpeg")
        return f"data:{kind};base64," + base64.b64encode(Path(path).read_bytes()).decode("ascii")
    return picture.get("url", "")


def batch(pictures, start, limit_bytes=6 * 1024 * 1024, limit_count=12):
    """How many pictures from `start` go in one page: at least one, at most
    `limit_count`, and no more than about `limit_bytes` together."""
    total, n = 0, 0
    for picture in pictures[start:start + limit_count]:
        size = picture.get("bytes") or 0
        if n and total + size > limit_bytes:
            break
        total += size
        n += 1
    return max(1, n)
