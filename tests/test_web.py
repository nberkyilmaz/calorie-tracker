"""The dashboard's words: every sentence a Turkish speaker can see has its line in tr.js."""

import importlib.util
import json
import re
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path

from calories import lifts

WEB = Path(__file__).resolve().parents[1] / "web"
SCRIPTS = ("app.js", "gym.js", "weight.js", "notes.js")
APP = "\n".join((WEB / name).read_text(encoding="utf-8") for name in SCRIPTS)
LIST = (WEB / "tr.js").read_text(encoding="utf-8")
STRING = r'"((?:[^"\\]|\\.)*)"'

# Hidden from a Turkish speaker, or the same in both.
ENGLISH_ONLY = {
    "A demo. Sam and every number here are made up. In the real one you log by talking to a voice chat.", "How it works",  # the demo is in English
    "In words", "Checks from the last import", "0", "90", "cm", "in", "."}


def unquote(text):
    return text.replace('\\"', '"')


def turkish():
    return {unquote(a): unquote(b) for a, b in re.findall(r"^\s*" + STRING + r":\s*" + STRING + ",", LIST, re.M)}


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.words, self.script = set(), False

    def handle_starttag(self, tag, attrs):
        self.script = tag == "script"
        self.words |= {value for name, value in attrs if name in ("placeholder", "aria-label")}

    def handle_endtag(self, tag):
        self.script = False

    def handle_data(self, data):
        words = " ".join(data.split())
        if words and not self.script:
            self.words.add(words)


class TurkishTest(unittest.TestCase):
    def test_every_line_of_the_list_is_read(self):
        self.assertEqual(len(turkish()), len(re.findall(r'^  "', LIST, re.M)))

    def test_the_words_in_the_page(self):
        page = Page()
        page.feed((WEB / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(page.words - set(turkish()) - ENGLISH_ONLY, set())

    def test_the_sentences_in_the_script(self):
        said = {unquote(sentence) for sentence in re.findall(r"\bsay\(\s*" + STRING, APP)}
        self.assertGreater(len(said), 60)
        self.assertEqual(said - set(turkish()), set())

    def test_every_script_is_on_the_page_and_watched_for_a_new_version(self):
        page = (WEB / "index.html").read_text(encoding="utf-8")
        for name in (*SCRIPTS, "tr.js"):
            self.assertIn(f'<script src="{name}"></script>', page)
            self.assertIn(f'"/{name}"', APP)
        self.assertEqual({path.name for path in WEB.glob("*.js")}, {*SCRIPTS, "tr.js"})

    @unittest.skipIf(sys.version_info < (3, 12), "3.12 made sum() more exact, so an average can differ in its last decimal")
    def test_the_demo_is_what_the_app_says_now(self):
        """A change to what the page gets has to reach the demo too: python scripts/demo.py"""
        spec = importlib.util.spec_from_file_location("demo", WEB.parent / "scripts" / "demo.py")
        demo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(demo)
        written = json.loads((WEB / "demo.json").read_text(encoding="utf-8"))
        self.assertEqual(written, json.loads(json.dumps(demo.build())))
        self.assertEqual(written["protein"]["behind"], True)
        self.assertGreater(len([lift for lift in written["lifts"] if len(lift.get("history", [])) > 5]), 8)

    def test_the_sentences_put_together_from_parts(self):
        for moved in ("same as", "down {change} from", "up {change} from"):
            for since in ("yesterday", "{since}"):
                self.assertIn(f"{{weight}}, {moved} {since}", turkish())

    def test_every_exercise_and_every_kind_of_day(self):
        names = {exercise.name for exercise in lifts._CATALOGUE}
        days = {label for _, label, _ in lifts._DAY_WORDS} | {label for label, _ in lifts._OTHER_GYM + lifts._CARDIO} | {"Gym", "Other"}
        days |= {group.capitalize() for group in lifts.DAYS}
        self.assertEqual((names | days) - set(turkish()), set())

    def test_the_home_screen_app(self):
        page = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('rel="apple-touch-icon" href="icon-180.png"', page)
        for name, short in (("manifest", "Calories"), ("manifest-tr", turkish()["Calories"])):
            manifest = json.loads((WEB / f"{name}.webmanifest").read_text(encoding="utf-8"))
            self.assertEqual(manifest["short_name"], short)
            for icon in manifest["icons"]:
                data = (WEB / icon["src"]).read_bytes()
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(f"{int.from_bytes(data[16:20])}x{int.from_bytes(data[20:24])}", icon["sizes"])

    def test_the_same_blanks_on_both_sides(self):
        for english, other in turkish().items():
            self.assertEqual(sorted(re.findall(r"\{\w+\}", english)), sorted(re.findall(r"\{\w+\}", other)), english)


if __name__ == "__main__":
    unittest.main()
