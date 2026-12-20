"""The skill on a fake bus: quiet minutes, stepping aside, voice, the pages
it sends to the screen, and the control panel."""
import base64

import pytest

from ovos_bus_client.message import Message

from conftest import add, params, photo


def utterance(text, **data):
    return Message("test", dict(data, utterance=text))


def quiet(skill, minutes):
    skill._clock.t += minutes * 60
    skill._check()


def test_after_quiet_minutes_the_pictures_come(skill, folder):
    add(folder, "a.jpg")
    add(folder, "b.jpg")
    quiet(skill, 4)
    assert skill.pages == []
    quiet(skill, 1.5)
    assert len(skill.pages) == 1 and skill._shown == "idle"
    p = params(skill.pages[0])
    assert len(p["pictures"]) == 2 and p["pictures"][0]["src"].startswith("data:image/jpeg;base64,")
    assert p["loop"] and p["seconds"] == 20 and p["fade"] == 2 and not p["go_on"]
    assert skill.said == []


def test_no_pictures_no_screensaver(skill):
    quiet(skill, 30)
    assert skill.pages == []


@pytest.mark.parametrize("name", ["recognizer_loop:wakeword", "recognizer_loop:record_begin",
                                  "ovos.listener.record.started", "ovos.utterance.handle", "ovos.utterance.speak"])
def test_a_screensaver_steps_aside_when_someone_speaks(skill, folder, name):
    add(folder, "a.jpg")
    quiet(skill, 6)
    skill.bus.emit(Message(name, {}))
    assert skill.released == 1 and skill._shown is None
    quiet(skill, 2)
    assert len(skill.pages) == 1                      # the quiet minutes start again


def test_pictures_asked_for_stay_when_someone_speaks(skill, folder):
    add(folder, "a.jpg")
    skill.handle_show(utterance("show my pictures"))
    assert skill._shown == "asked" and skill.said == ["Here are your pictures."]
    skill.bus.emit(Message("recognizer_loop:wakeword", {}))
    skill.bus.emit(Message("recognizer_loop:utterance", {"utterances": ["next picture"]}))
    assert skill.released == 0 and skill._shown == "asked"


def test_without_pictures_it_says_where_to_add_them(skill):
    skill.handle_show(utterance("show my pictures"))
    assert skill.pages == [] and "control panel" in skill.said[0]


def test_another_page_takes_the_screen(skill, folder):
    add(folder, "a.jpg")
    skill.handle_show(utterance("show my pictures"))
    skill.bus.emit(Message("gui.page.show", {"__from": "ovos-skill-weather.openvoiceos"}))
    assert skill._shown is None and skill.released == 0     # theirs now; nothing to release


def test_a_skill_holding_the_screen_keeps_it(skill, folder):
    add(folder, "a.jpg")
    skill.bus.emit(Message("gui.page.show", {"__from": "coach", "__idle": True}))
    quiet(skill, 30)
    assert skill.pages == []
    skill.bus.emit(Message("mycroft.gui.screen.close", {"skill_id": "coach"}))
    quiet(skill, 6)
    assert len(skill.pages) == 1


def test_hygge_is_not_something_happening(skill, folder):
    """Hygge's scenes don't hold the pictures back: the photo frame comes
    over them (and Hygge steps aside for it)."""
    add(folder, "a.jpg")
    quiet(skill, 3)
    skill.bus.emit(Message("gui.page.show", {"__from": "ovos-skill-hygge.emkay-voice", "__idle": True}))
    quiet(skill, 2.5)
    assert len(skill.pages) == 1


def test_not_at_night(skill, folder):
    import datetime
    add(folder, "a.jpg")
    skill.settings.update(night=True, night_from="23:00", night_to="07:00")
    skill._now = lambda: datetime.datetime(2026, 12, 9, 2, 0)
    quiet(skill, 30)
    assert skill.pages == []
    skill._now = lambda: datetime.datetime(2026, 12, 9, 8, 0)
    quiet(skill, 1)
    assert len(skill.pages) == 1


def test_an_album(skill, folder):
    add(folder, "loose.jpg")
    add(folder, "Summer/beach.jpg")
    add(folder, "Summer/boat.jpg")
    skill.handle_album(utterance("show the pictures from summer", album="summer"))
    assert skill.said == ["The pictures from Summer."]
    assert len(params(skill.pages[0])["pictures"]) == 2


def test_an_album_that_isnt_there(skill, folder):
    add(folder, "Summer/beach.jpg")
    skill.handle_album(utterance("show the pictures from winter", album="winter"))
    assert skill.pages == [] and skill.said == ["I can't find that album. You have Summer."]


def test_next_fades_straight_on_from_the_picture_shown(skill, folder):
    for n in "abc":
        add(folder, f"{n}.jpg", photo(40, 30, colour=(ord(n), 0, 0)))
    skill.handle_show(utterance("show my pictures"))
    first = params(skill.pages[0])["pictures"]
    skill._clock.t += 25                                   # the second is on the screen
    skill.handle_next(utterance("next picture"))
    p = params(skill.pages[-1])
    assert p["lead"] and p["lead_stay"] == 0 and p["go_on"]
    assert p["pictures"][0]["src"] == first[1]["src"] and p["pictures"][1]["src"] == first[2]["src"]


def test_pause_and_go_on(skill, folder):
    for n in "abc":
        add(folder, f"{n}.jpg", photo(40, 30, colour=(ord(n), 0, 0)))
    skill.handle_show(utterance("show my pictures"))
    first = params(skill.pages[0])["pictures"]
    skill.handle_pause(utterance("pause the pictures"))
    p = params(skill.pages[-1])
    assert p["seconds"] == 0 and len(p["pictures"]) == 1 and p["pictures"][0]["src"] == first[0]["src"]
    skill._clock.t += 600                                  # it stays
    skill.handle_resume(utterance("continue the pictures"))
    p = params(skill.pages[-1])
    assert p["lead"] and p["pictures"][0]["src"] == first[0]["src"] and p["pictures"][1]["src"] == first[1]["src"]


def test_many_pictures_go_page_by_page(skill, folder):
    for n in range(30):
        add(folder, f"{n:02}.jpg", photo(40, 30, colour=(n * 8, 0, 0)))
    skill.settings["order"] = "name"
    skill.handle_show(utterance("show my pictures"))
    p = params(skill.pages[0])
    assert len(p["pictures"]) == 12 and not p["loop"]
    seconds, fn, args = skill.timers[-1]
    assert fn == skill._next_page and seconds == 11 * 22 + 2 + 0.5
    fn(*args)
    p2 = params(skill.pages[-1])
    assert p2["lead"] and p2["go_on"] and p2["pictures"][0]["src"] == p["pictures"][-1]["src"]
    assert len(p2["pictures"]) == 13                       # the lead and the next twelve
    # a timer from a page that was replaced does nothing
    fn(*args)
    assert len(skill.pages) == 2


def test_stop(skill, folder):
    add(folder, "a.jpg")
    skill.handle_show(utterance("show my pictures"))
    assert skill.can_stop() and skill.stop()
    assert skill.released == 1 and not skill.can_stop()


def test_screensaver_off_and_on(skill, folder):
    add(folder, "a.jpg")
    skill.handle_off(utterance("turn off the photo frame as screensaver"))
    quiet(skill, 30)
    assert skill.pages == []
    skill.handle_on(utterance("turn on the photo frame as screensaver"))
    assert "5 minutes" in skill.said[-1]
    quiet(skill, 6)
    assert len(skill.pages) == 1


def test_count(skill, folder):
    add(folder, "a.jpg")
    add(folder, "Summer/b.jpg")
    add(folder, "Winter/c.jpg")
    skill.handle_count(utterance("how many pictures do you have"))
    assert skill.said == ["There are 3 pictures in the photo frame, in 2 albums: Summer and Winter."]


def test_settings_reach_the_page(skill, folder):
    add(folder, "a.jpg")
    skill.settings.update(seconds=45, fade=4, fit="fill", zoom=True, clock=True, date=True)
    skill.handle_show(utterance("show my pictures"))
    p = params(skill.pages[0])
    assert (p["seconds"], p["fade"], p["fit"], p["zoom"], p["clock"], p["date"]) == (45, 4, "fill", True, True, True)
    assert p["pictures"][0]["date"]                        # the file's time


# -- the control panel -------------------------------------------------------------

def ask(skill, msg_type, **data):
    answers = []
    skill.bus.on(msg_type + ".response", lambda m: answers.append(m.data))
    skill.bus.emit(Message(msg_type, data))
    return answers[-1]


def test_panel_upload_in_parts(skill, folder):
    data = photo()
    # the panel sends the file in parts, each part's bytes as base64
    raw = [data[i:i + 20000] for i in range(0, len(data), 20000)]
    assert len(raw) > 1
    answers = [ask(skill, "ovos.photoframe.upload", upload="u1", name="IMG_0001.JPG", part=i,
                   parts=len(raw), data=base64.b64encode(c).decode(), album="Summer")
               for i, c in enumerate(raw)]
    assert answers[:-1] == [{"part": i} for i in range(len(raw) - 1)]
    assert answers[-1] == {"saved": "Summer/IMG_0001.jpg"}
    from PIL import Image
    img = Image.open(folder / "Summer" / "IMG_0001.jpg")
    assert max(img.size) == 1920
    exif = img.getexif()
    assert not exif.get_ifd(0x8825) and 0x0110 not in exif       # no location, no phone
    assert ask(skill, "ovos.photoframe.status")["count"] == 1


def test_panel_upload_refuses_what_isnt_a_picture(skill):
    answer = ask(skill, "ovos.photoframe.upload", upload="u2", name="notes.txt", part=0, parts=1,
                 data=base64.b64encode(b"hello").decode())
    assert answer == {"error": "photoframe.err.format"}


def test_panel_lists_shows_and_deletes(skill, folder):
    add(folder, "a.jpg")
    add(folder, "Summer/b.jpg")
    items = ask(skill, "ovos.photoframe.pictures")["items"]
    assert [i["id"] for i in items] == ["a.jpg", "Summer/b.jpg"] and items[0]["album"] == "-"
    assert ask(skill, "ovos.photoframe.show", id="Summer/b.jpg") == {"shown": True}
    assert ask(skill, "ovos.photoframe.delete", id="Summer/b.jpg") == {"deleted": True}
    assert not (folder / "Summer" / "b.jpg").exists()
    assert ask(skill, "ovos.photoframe.delete", id="../../etc/passwd") == {"error": "photoframe.err.gone"}
    assert ask(skill, "ovos.photoframe.delete", id="web/abc") == {"error": "photoframe.err.web"}


def test_web_pictures_are_fetched_and_kept(skill, monkeypatch):
    import requests
    pic = photo(2600, 1000)

    class Answer:
        def __init__(self, body, kind):
            self.content, self.headers, self.text = body, {"content-type": kind}, body.decode("latin-1")

        def raise_for_status(self):
            pass

    def get(url, **kw):
        if url.endswith("/album/"):
            return Answer(b'<a href="one.jpg">one</a> <a href="two.JPG">two</a> <a href="notes.txt">x</a>', "text/html")
        return Answer(pic, "image/jpeg")
    monkeypatch.setattr(requests, "get", get)
    skill._fetch(["https://example.org/album/"])
    pictures = skill._pictures()
    assert len(pictures) == 2 and all(p.get("path") for p in pictures)
    skill.handle_show(utterance("show my pictures"))
    assert params(skill.pages[0])["pictures"][0]["src"].startswith("data:image/jpeg")
