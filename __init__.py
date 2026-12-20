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

"""Photo frame: your own pictures on the screen, one at a time, each fading
gently into the next.

It comes by itself after a few quiet minutes, like a screensaver, and goes
the moment someone talks to the assistant - or you start it right away:
"show my pictures". The pictures come from a folder (its sub-folders are
albums) and from web addresses; new ones are uploaded from the control
panel, made smaller and stripped of their location first. Made for Emkay,
works on any OpenVoiceOS with a screen that can show web pages. See README.md.
"""
import base64
import datetime
import json
import random
import threading
import time
from pathlib import Path

from ovos_bus_client.message import Message
from ovos_bus_names import add_event_both, is_name
from ovos_utils import classproperty
from ovos_utils.log import LOG
from ovos_utils.process_utils import RuntimeRequirements
from ovos_workshop.decorators import intent_handler
from ovos_workshop.skills import OVOSSkill

from . import library

BUS = "ovos.photoframe."
HERE = Path(__file__).resolve().parent
DEFAULTS = {
    "enabled": True,          # comes by itself when it's quiet
    "idle_minutes": 5,
    "seconds": 20,            # each picture stays this long
    "fade": 2,                # and fades into the next this long
    "order": "shuffle",       # shuffle, date or name
    "fit": "whole",           # whole (blurred copy behind) or fill
    "zoom": False,
    "clock": False,
    "date": False,
    "night": False,           # not as screensaver at night
    "night_from": "23:00",
    "night_to": "07:00",
    "folder": "",             # "" is the skill's own pictures folder
    "urls": [],
    "refresh_hours": 6,
    "size": 1920,             # longest side of a kept picture, 0: as it is
    "quality": 85,
}
#: how often the skill looks whether it is quiet enough (seconds)
CHECK_SECONDS = 20
#: what someone doing something sounds like on the bus
ACTIVITY = ("recognizer_loop:wakeword", "recognizer_loop:record_begin",
            "recognizer_loop:utterance", "speak")
#: other screensavers: their pages are not "something happening", and the
#: photo frame may come over them (Hygge steps aside for it)
SCREENSAVERS = ("ovos-skill-hygge",)
#: an upload larger than this is refused
MAX_UPLOAD = 40 * 1024 * 1024


class PhotoFrameSkill(OVOSSkill):

    @classproperty
    def runtime_requirements(self):
        # pictures on the device need nothing; web addresses are fetched when
        # there is a network, and kept so the frame works without one
        return RuntimeRequirements(
            internet_before_load=False, network_before_load=False,
            requires_internet=False, requires_network=False,
            no_internet_fallback=True, no_network_fallback=True)

    def __init__(self, *args, **kwargs):
        self._clock = time.monotonic             # the tests use their own
        self._now = datetime.datetime.now        # the tests use their own
        self._quiet_since = time.monotonic()
        self._shown = None             # "idle" or "asked" while on the screen
        self._list = []                # the pictures of this showing, in order
        self._page = {}                # what the screen got last: start, count, lead, time, paused, loop
        self._gen = 0                  # a timer from an older page does nothing
        self._playing = False
        self._holding = {}
        self._web = []                 # the pictures from the web addresses
        self._uploads = {}             # upload id -> {"parts": {...}, "bytes": n}
        self._timer = None
        self._lock = threading.Lock()
        super().__init__(*args, **kwargs)

    def initialize(self):
        self._quiet_since = self._clock()
        for msg_type in ACTIVITY:
            add_event_both(self, msg_type, self.handle_activity)   # and its ovos.* name, once
        self.add_event("gui.page.show", self.handle_page)
        self.add_event("mycroft.gui.screen.close", self.handle_page_closed)
        self.add_event("ovos.common_play.player.state", self.handle_player_state)
        for msg_type, handler in (("status", self.handle_panel_status),
                                  ("pictures", self.handle_panel_pictures),
                                  ("start", self.handle_panel_start),
                                  ("stop", self.handle_panel_stop),
                                  ("show", self.handle_panel_show),
                                  ("delete", self.handle_panel_delete),
                                  ("refresh", self.handle_panel_refresh),
                                  ("upload", self.handle_panel_upload),
                                  ("next", lambda m: self._step(1)),
                                  ("previous", lambda m: self._step(-1))):
            self.add_event(BUS + msg_type, handler)
        self.settings_change_callback = self._settings_changed
        self._later(CHECK_SECONDS, self._check)
        self._refresh_later(5)

    def shutdown(self):
        if self._timer:
            self._timer.cancel()
        super().shutdown()

    # -- settings and texts -------------------------------------------------

    def _setting(self, key):
        value = self.settings.get(key)
        return DEFAULTS[key] if value is None or value == "" and DEFAULTS[key] != "" else value

    def _flag(self, key):
        value = self._setting(key)
        if isinstance(value, str):
            return value.strip().lower() not in ("false", "0", "no", "off", "")
        return bool(value)

    def _number(self, key, low, high):
        try:
            return max(low, min(high, float(self._setting(key))))
        except (TypeError, ValueError):
            return DEFAULTS[key]

    def _urls(self):
        urls = self._setting("urls")
        if isinstance(urls, str):
            urls = urls.split()
        return [u.strip() for u in urls or [] if u.strip().startswith(("http://", "https://"))]

    def _folder(self):
        folder = str(self._setting("folder") or "").strip()
        return Path(folder).expanduser() if folder else Path(self.file_system.path) / "pictures"

    def _cache(self):
        return Path(self.file_system.path) / "web"

    def _texts(self):
        return self.resources.load_json_file("photoframe.json")

    def _say(self, key, **values):
        text = self._texts()["say"][key]
        if isinstance(text, list):
            text = random.choice(text)
        self.speak(text.format(**values))

    def _settings_changed(self):
        self._refresh_later(1)
        if self._shown and self._page:
            current = self._current()
            self._settle(current)
            self._show_from(current + 1, lead=True, lead_stay=self._number("seconds", 3, 3600))

    # -- the pictures -------------------------------------------------------------

    def _pictures(self, album=None):
        """Every picture there is now (or one album's), the folder's and the web's."""
        found = library.scan(self._folder())
        with self._lock:
            web = [p for p in self._web if p.get("path") or not p.get("auth")]
        if album:
            return [p for p in found if p["album"] == album]
        return found + web

    def _refresh_later(self, seconds):
        self._later(seconds, self._refresh)

    def _refresh(self):
        """Fetch the web addresses' pictures again, and keep them."""
        urls = self._urls()
        if urls:
            threading.Thread(target=self._fetch, args=(urls,), daemon=True).start()
        else:
            with self._lock:
                self._web = []
            library.forget_cache(self._cache(), [])
        self._refresh_later(self._number("refresh_hours", 1, 24 * 7) * 3600)

    def _fetch(self, urls):
        import requests                          # only needed for the web

        def get(url):
            r = requests.get(url, timeout=20)
            r.raise_for_status()
            return r.headers.get("content-type", ""), r.content

        def propfind(url, auth):
            r = requests.request("PROPFIND", url, auth=auth, data=library.PROPFIND,
                                 headers={"Depth": "1"}, timeout=20)
            r.raise_for_status()
            return r.text

        size, quality = int(self._number("size", 0, 8000)), int(self._number("quality", 40, 100))
        pictures = []
        for url in urls:
            share = library.nextcloud_share(url)
            auth = (share[1], "") if share else None
            try:
                found = library.list_url(url, get, propfind)
            except Exception as e:
                LOG.warning(f"photo frame: can't read {url}: {e}")
                # keep what we had from it
                with self._lock:
                    pictures += [p for p in self._web if p.get("source") == url]
                continue
            for address in found[:2000]:
                picture = library.web_picture(address, self._cache(), auth)
                picture["source"] = url
                if not picture.get("path"):
                    try:
                        r = requests.get(address, auth=auth, timeout=30)
                        r.raise_for_status()
                        library.cache_picture(picture, self._cache(), r.content, size, quality)
                    except Exception as e:      # shown from its address, if it can be
                        LOG.debug(f"photo frame: not kept {address}: {e}")
                pictures.append(picture)
        with self._lock:
            self._web = pictures
        library.forget_cache(self._cache(), [p["id"] for p in pictures if p.get("path")])
        LOG.info(f"photo frame: {len(pictures)} pictures from {len(urls)} web addresses")

    # -- quiet or busy ---------------------------------------------------------

    def _later(self, seconds, fn, *args):
        """fn(*args) in `seconds`, beside the skill (on Emkay, on the browser's
        event loop)."""
        timer = threading.Timer(seconds, fn, args)
        timer.daemon = True
        timer.start()
        if fn == self._check:
            self._timer = timer

    def handle_activity(self, message):
        """Someone talks to the assistant, or it speaks: not quiet any more.
        A screensaver steps aside; pictures someone asked for stay until
        they're stopped or something else takes the screen."""
        if is_name(message.msg_type, "speak") and message.context.get("skill_id") == self.skill_id:
            return
        self._quiet_since = self._clock()
        if self._shown == "idle":
            self._hide()

    def handle_page(self, message):
        source = message.data.get("__from") or ""
        if source == self.skill_id or source.startswith(SCREENSAVERS):
            return                                # ours, or another screensaver
        keep = message.data.get("__idle")
        if keep is True:
            self._holding[source] = float("inf")
        elif isinstance(keep, (int, float)) and keep > 0:
            self._holding[source] = self._clock() + keep
        self._quiet_since = self._clock()
        if self._shown:                           # it took the screen
            self._gone()

    def handle_page_closed(self, message):
        if message.data.get("skill_id") == self.skill_id:
            return
        self._holding.pop(message.data.get("skill_id"), None)
        self._quiet_since = self._clock()

    def handle_player_state(self, message):
        self._playing = message.data.get("state") == 1
        self._quiet_since = self._clock()

    def _check(self):
        try:
            if self._quiet_enough():
                pictures = self._pictures()
                if pictures:
                    self._start(pictures, "idle")
        finally:
            self._later(CHECK_SECONDS, self._check)

    def _night(self):
        if not self._flag("night"):
            return False
        try:
            start = datetime.time.fromisoformat(str(self._setting("night_from")))
            end = datetime.time.fromisoformat(str(self._setting("night_to")))
        except ValueError:
            return False
        now = self._now().time()
        return start <= now < end if start < end else (now >= start or now < end)

    def _quiet_enough(self):
        now = self._clock()
        held = any(until > now for until in self._holding.values())
        return (self._flag("enabled") and self._shown is None and not self._playing and not held
                and not self._night()
                and now - self._quiet_since >= self._number("idle_minutes", 1, 240) * 60)

    # -- the screen --------------------------------------------------------------

    def _step_seconds(self):
        return self._number("seconds", 3, 3600) + self._number("fade", 0, 10)

    def _start(self, pictures, how, start_id=None):
        self._list = library.order(pictures, self._setting("order"), random.shuffle)
        start = next((i for i, p in enumerate(self._list) if p["id"] == start_id), 0)
        self._shown = how
        self._show_from(start)

    def _show_from(self, start, lead=False, lead_stay=0.0, paused=False):
        """Put pictures on the screen from list[start] on. With `lead`, the
        picture on the screen now comes first and stays `lead_stay` seconds;
        the screen goes on by itself, and the skill sends the next page when
        this one has been shown."""
        pictures = self._list
        if not pictures:
            return
        n = len(pictures)
        start %= n
        current = pictures[self._current()] if lead and self._page else None
        if paused:
            page, loop = [current or pictures[start]], False
        else:
            ring = pictures[start:] + pictures[:start]
            count = library.batch(ring, 0)
            page, loop = ring[:count], count >= n
            if current is not None:
                page = [current] + page
        params = {
            "pictures": [{"src": library.src(p), "date": p.get("date")} for p in page],
            "seconds": 0 if paused else self._number("seconds", 3, 3600),
            "fade": self._number("fade", 0, 10),
            "fit": "fill" if self._setting("fit") == "fill" else "whole",
            "zoom": self._flag("zoom"), "clock": self._flag("clock"), "date": self._flag("date"),
            "lang": self.lang, "go_on": current is not None or paused,
            "lead": current is not None, "lead_stay": lead_stay, "loop": loop,
        }
        html = (HERE / "frame" / "frame.html").read_text(encoding="utf-8")
        a, b = html.index("/*PARAMS*/"), html.index("/*END*/") + len("/*END*/")
        html = html[:a] + json.dumps(params) + html[b:]
        with self._lock:
            self._gen += 1
            gen = self._gen
            self._page = {"start": pictures.index(current) if paused and current is not None else start,
                          "count": 1 if paused else len(page) - (current is not None),
                          "lead": current is not None, "lead_stay": lead_stay,
                          "time": self._clock(), "paused": paused, "loop": loop}
            self.gui.show_html(html, override_idle=True)
        self.bus.emit(Message(BUS + "shown", {"pictures": len(pictures), "asked": self._shown == "asked"}))
        if not paused and not loop:
            # when the last of this page has faded in, the next page takes over
            # with it as its lead
            count = self._page["count"]
            wait = (lead_stay + self._number("fade", 0, 10) if current is not None else 0) \
                + (count - 1) * self._step_seconds() + self._number("fade", 0, 10) + 0.5
            self._later(wait, self._next_page, gen)

    def _settle(self, index):
        """The skill knows the picture on the screen is list[index]."""
        self._page = dict(self._page, start=index, count=1, lead=False, time=self._clock(),
                          paused=True, loop=False)

    def _next_page(self, gen):
        if gen != self._gen or not self._shown:
            return
        last = (self._page["start"] + self._page["count"] - 1) % len(self._list)
        self._settle(last)
        self._show_from(last + 1, lead=True, lead_stay=self._number("seconds", 3, 3600))

    def _current(self):
        """The index of the picture on the screen now (as near as the skill knows)."""
        if not self._page or not self._list:
            return 0
        page, n = self._page, len(self._list)
        if page["paused"]:
            return page["start"] % n
        elapsed = self._clock() - page["time"]
        if page["lead"]:
            if elapsed < page["lead_stay"] + self._number("fade", 0, 10):
                return (page["start"] - 1) % n if page["count"] else page["start"]
            elapsed -= page["lead_stay"] + self._number("fade", 0, 10)
        steps = int(elapsed // self._step_seconds())
        if page["loop"]:
            return (page["start"] + steps % max(1, page["count"])) % n
        return (page["start"] + min(steps, page["count"] - 1)) % n

    def _step(self, by):
        """The next or the previous picture, now."""
        if not self._shown or not self._list:
            return False
        current = self._current()
        self._settle(current)
        # the picture on the screen fades straight into the next (or the
        # previous) one, and the pictures go on from there
        self._show_from(current + by, lead=True, lead_stay=0)
        return True

    def _gone(self):
        """Something else took the screen."""
        with self._lock:
            self._gen += 1
            self._shown = None
            self._page = {}
        self.bus.emit(Message(BUS + "hidden", {}))

    def _hide(self):
        with self._lock:
            if self._shown is None:
                return
            self._gen += 1
            self._shown = None
            self._page = {}
            self.gui.release()
        self._quiet_since = self._clock()
        self.bus.emit(Message(BUS + "hidden", {}))

    # -- what you can say ----------------------------------------------------------

    def _ask(self, album=None, start_id=None):
        pictures = self._pictures(album)
        if not pictures:
            self._say("no_pictures")
            return False
        self._start(pictures, "asked", start_id)
        return True

    @intent_handler("show.intent")
    def handle_show(self, message):
        """"Show my pictures": the pictures, right away."""
        names = library.albums(self._pictures())
        album = library.find_album(names, message.data.get("album") or "")
        if album:
            self._say("showing_album", album=album)
            self._ask(album)
            return
        if self._pictures():
            self._say("showing")
        self._ask()

    @intent_handler("album.intent")
    def handle_album(self, message):
        """"Show the pictures from Summer": one album."""
        names = library.albums(self._pictures())
        album = library.find_album(names, message.data.get("album") or message.data.get("utterance"))
        if not album:
            if names:
                self._say("no_album", albums=self._join(names))
            else:
                self._say("no_albums")
            return
        self._say("showing_album", album=album)
        self._ask(album)

    @intent_handler("next.intent")
    def handle_next(self, message):
        if not self._step(1):
            self._ask()

    @intent_handler("previous.intent")
    def handle_previous(self, message):
        if not self._step(-1):
            self._ask()

    @intent_handler("pause.intent")
    def handle_pause(self, message):
        if not self._shown:
            self._ask()
            return
        self._shown = "asked"               # paused pictures stay
        current = self._current()
        self._settle(current)
        self._show_from(current, lead=True, paused=True)

    @intent_handler("resume.intent")
    def handle_resume(self, message):
        if not self._shown:
            self._ask()
            return
        self._shown = "asked"
        current = self._current()
        self._settle(current)
        self._show_from(current + 1, lead=True, lead_stay=self._number("fade", 0, 10))

    @intent_handler("hide.intent")
    def handle_hide(self, message):
        self._hide()

    @intent_handler("count.intent")
    def handle_count(self, message):
        pictures = self._pictures()
        names = library.albums(pictures)
        if not pictures:
            self._say("no_pictures")
        elif names:
            self._say("count_albums", count=len(pictures), albums=len(names), names=self._join(names))
        else:
            self._say("count", count=len(pictures))

    @intent_handler("off.intent")
    def handle_off(self, message):
        self.settings["enabled"] = False
        self.settings.store()
        if self._shown == "idle":
            self._hide()
        self._say("off")

    @intent_handler("on.intent")
    def handle_on(self, message):
        self.settings["enabled"] = True
        self.settings.store()
        self._say("on" if self._pictures() else "on_empty",
                  minutes=int(self._number("idle_minutes", 1, 240)))

    def _join(self, names):
        names = [n.replace("_", " ") for n in names]
        word = self._texts()["say"]["and"]
        return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" {word} " + names[-1]

    def can_stop(self, message=None) -> bool:
        return self._shown is not None

    def stop(self):
        if self._shown is not None:
            self._hide()
            return True
        return False

    # -- the control panel -----------------------------------------------------------

    def handle_panel_status(self, message):
        pictures = self._pictures()
        names = library.albums(pictures)
        with self._lock:
            web = len(self._web)
        self.bus.emit(message.response({
            "count": len(pictures), "albums": len(names), "album_names": names,
            "web": web, "folder": str(self._folder()), "shown": bool(self._shown),
            "enabled": self._flag("enabled"), "empty": not pictures}))

    def handle_panel_pictures(self, message):
        items = [{"id": p["id"], "name": p["name"], "album": p["album"] or "-",
                  "date": int(p["date"]) if p.get("date") else None,
                  "web": p["id"].startswith("web/")}
                 for p in sorted(self._pictures(), key=lambda p: (p["album"].lower(), p["name"].lower()))]
        self.bus.emit(message.response({"items": items[:1000]}))

    def handle_panel_start(self, message):
        self.bus.emit(message.response({"shown": self._ask()}))

    def handle_panel_stop(self, message):
        self.bus.emit(message.response({"hidden": self.stop()}))

    def handle_panel_show(self, message):
        picture = (message.data or {}).get("id")
        self.bus.emit(message.response({"shown": self._ask(start_id=picture)}))

    def handle_panel_delete(self, message):
        picture = (message.data or {}).get("id") or ""
        if picture.startswith("web/"):
            self.bus.emit(message.response({"error": "photoframe.err.web"}))
            return
        ok = library.delete(self._folder(), picture)
        self.bus.emit(message.response({"deleted": ok} if ok else {"error": "photoframe.err.gone"}))

    def handle_panel_refresh(self, message):
        urls = self._urls()
        if urls:
            threading.Thread(target=self._fetch, args=(urls,), daemon=True).start()
        self.bus.emit(message.response({"refreshing": bool(urls)}))

    def handle_panel_upload(self, message):
        """A picture from the control panel, in parts of 512 KB."""
        data = message.data or {}
        key = str(data.get("upload") or "")
        try:
            part, parts = int(data.get("part", 0)), int(data.get("parts", 1))
            chunk = base64.b64decode(data.get("data") or "")
        except (TypeError, ValueError):
            self.bus.emit(message.response({"error": "photoframe.err.upload"}))
            return
        upload = self._uploads.setdefault(key, {"parts": {}, "bytes": 0})
        upload["parts"][part] = chunk
        upload["bytes"] += len(chunk)
        if upload["bytes"] > MAX_UPLOAD:
            self._uploads.pop(key, None)
            self.bus.emit(message.response({"error": "photoframe.err.big"}))
            return
        if len(upload["parts"]) < parts:
            self.bus.emit(message.response({"part": part}))
            return
        self._uploads.pop(key, None)
        body = b"".join(upload["parts"][i] for i in range(parts) if i in upload["parts"])
        try:
            saved = library.save(self._folder(), data.get("album") or "", data.get("name") or "picture.jpg",
                                 body, int(self._number("size", 0, 8000)), int(self._number("quality", 40, 100)))
        except ValueError:
            self.bus.emit(message.response({"error": "photoframe.err.format"}))
            return
        except OSError as e:
            LOG.error(f"photo frame: can't keep the picture: {e}")
            self.bus.emit(message.response({"error": "photoframe.err.save"}))
            return
        self.bus.emit(message.response({"saved": saved}))
