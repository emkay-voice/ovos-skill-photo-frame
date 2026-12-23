"""Shared fixtures. The package is installed (pip install -e .), so it is
imported as ovos_skill_photo_frame."""
import datetime
import io
import itertools
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# keep the tests' configuration and data out of the user's folders
_TMP = tempfile.mkdtemp(prefix="photoframe-tests-")
os.environ["XDG_CONFIG_HOME"] = os.path.join(_TMP, "config")
os.environ["XDG_DATA_HOME"] = os.path.join(_TMP, "data")

import pytest  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
#: Emkay's languages (emkay-voice/design's languages.json) have every text. Other
#: languages come one file at a time from OVOS Localize, so they may be partial.
LANGS = ["ca-ES", "da-DK", "de-DE", "en-US", "es-ES", "eu-ES", "fr-FR", "gl-ES", "it-IT", "nb-NO", "nl-NL",
         "pt-BR", "pt-PT", "sv-SE"]
_ids = itertools.count(1)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def photo(width=3000, height=2000, colour=(200, 120, 40), gps=True, when="2024:07:14 15:30:00"):
    """A JPEG like a phone's: big, with a date and a location in its EXIF."""
    from PIL import Image
    img = Image.new("RGB", (width, height), colour)
    exif = Image.Exif()
    exif[0x0110] = "Test phone"                               # Model
    exif.get_ifd(0x8769)[36867] = when                        # DateTimeOriginal
    if gps:
        exif.get_ifd(0x8825).update({1: "N", 2: (55.0, 59.0, 0.0), 3: "E", 4: (12.0, 30.0, 0.0)})
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90, exif=exif)
    return out.getvalue()


class Clock:
    """A clock the tests move on by hand."""

    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "pictures"


def add(folder, name, data=None):
    path = Path(folder) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data or photo(400, 300))
    return path


@pytest.fixture
def skill(folder):
    from ovos_utils.fakebus import FakeBus
    from ovos_skill_photo_frame import PhotoFrameSkill
    import ovos_skill_photo_frame as package
    PhotoFrameSkill.__del__ = lambda self: None
    package.random.choice = lambda options: options[0]     # the first way of saying it
    package.random.shuffle = lambda items: None
    s = PhotoFrameSkill(bus=FakeBus(), skill_id=f"ovos-skill-photo-frame.test{next(_ids)}")
    s.said, s.pages, s.released, s.timers = [], [], 0, []
    s.speak = lambda text, *a, **k: s.said.append(text)
    s.gui.show_html = lambda html, **k: s.pages.append(html)

    def release():
        s.released += 1
    s.gui.release = release
    s._later = lambda seconds, fn, *args: s.timers.append((seconds, fn, args))
    s._clock = Clock()
    s._now = lambda: datetime.datetime(2026, 12, 9, 15, 0)
    s._quiet_since = s._clock()
    s.settings["folder"] = str(folder)
    yield s
    s.shutdown()


def params(html):
    """The PARAMS a page was given."""
    start = html.index("const PARAMS = ") + len("const PARAMS = ")
    return json.loads(html[start:html.index(";\n", start)])
