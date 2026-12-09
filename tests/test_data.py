"""Every language has every text, and the control panel's page agrees with them."""
import json
import re

import pytest

from conftest import LANGS, ROOT, load

INTENTS = ("show", "album", "next", "previous", "pause", "resume", "hide", "off", "on", "count")


def _fields(text):
    return [set(re.findall(r"\{\w+\}", t)) for t in (text if isinstance(text, list) else [text])]


@pytest.mark.parametrize("lang", LANGS)
def test_every_language_has_every_text(lang):
    english = load(ROOT / "locale" / "en-US" / "photoframe.json")
    texts = load(ROOT / "locale" / lang / "photoframe.json")
    assert set(texts["say"]) == set(english["say"])
    for key, text in english["say"].items():
        wanted = _fields(text)[0]
        for fields in _fields(texts["say"][key]):
            assert fields == wanted, (lang, key)


@pytest.mark.parametrize("lang", LANGS)
def test_intents(lang):
    for name in INTENTS:
        lines = [l for l in (ROOT / "locale" / lang / f"{name}.intent").read_text(encoding="utf-8").splitlines() if l]
        assert len(lines) >= 2, (lang, name)
        for line in lines:
            assert line.count("(") == line.count(")") and line.count("[") == line.count("]")
            assert "||" not in line and "(|" not in line and "|)" not in line
            assert set(re.findall(r"\{(\w+)\}", line)) <= ({"album"} if name == "album" else set()), (lang, line)


@pytest.mark.parametrize("lang", LANGS)
def test_skill_json(lang):
    info = load(ROOT / "locale" / lang / "skill.json")
    assert info["skill_id"] == "ovos-skill-photo-frame.emkay-voice" and info["author"] == "emkay-voice"
    assert info["license"] == "Apache-2.0" and "emkay" in info["tags"]
    assert info["icon"].endswith("/main/icon.png") and len(info["examples"]) >= 5


@pytest.mark.parametrize("lang", LANGS)
def test_control_panel_texts(lang):
    page = (ROOT / "controlpanel.json").read_text(encoding="utf-8")
    wanted = set(re.findall(r'"(photoframe\.[\w.]+)"', page))
    texts = load(ROOT / "locale" / lang / "controlpanel.json")
    english = load(ROOT / "locale" / "en-US" / "controlpanel.json")
    assert wanted <= set(texts), sorted(wanted - set(texts))
    assert set(texts) == set(english)


def test_every_error_the_skill_answers_has_a_text():
    code = (ROOT / "__init__.py").read_text(encoding="utf-8")
    errors = set(re.findall(r'"(photoframe\.err\.\w+)"', code))
    assert errors and errors <= set(load(ROOT / "locale" / "en-US" / "controlpanel.json"))


def test_page_messages_are_the_skills():
    page = load(ROOT / "controlpanel.json")
    sent = set(re.findall(r'"(ovos\.photoframe\.\w+)"', json.dumps(page)))
    code = (ROOT / "__init__.py").read_text(encoding="utf-8")
    handled = {"ovos.photoframe." + m for m in re.findall(r'\("(\w+)", ', code)}
    assert sent <= handled, sorted(sent - handled)


def _expand(line):
    import itertools
    parts = re.split(r"(\([^)]*\)|\[[^\]]*\])", line)
    options = [p[1:-1].split("|") if p.startswith("(") else [p[1:-1], ""] if p.startswith("[") else [p]
               for p in parts]
    return {re.sub(r"\s+", " ", "".join(c)).strip() for c in itertools.product(*options)}


@pytest.mark.parametrize("lang", LANGS)
def test_golden_utterances_match_the_intents(lang):
    path = ROOT / "test" / "end2end" / f"golden_utterances_{lang}.jsonl"
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert rows
    for row in rows:
        assert row["lang"] == lang and row["skill_id"] == "ovos-skill-photo-frame.emkay-voice"
        name = row["intent_label"].removesuffix(".intent")
        lines = (ROOT / "locale" / lang / f"{name}.intent").read_text(encoding="utf-8").splitlines()
        sentences = set().union(*(_expand(l) for l in lines if l))
        pattern = [re.escape(s).replace(r"\{album\}", ".+") for s in sentences]
        assert any(re.fullmatch(p, row["utterance"].lower()) for p in pattern), (lang, row["utterance"])
