"""The dashboard's words: every sentence a Turkish speaker can see has its line in tr.js."""

import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
APP = (WEB / "app.js").read_text(encoding="utf-8")
LIST = (WEB / "tr.js").read_text(encoding="utf-8")
STRING = r'"((?:[^"\\]|\\.)*)"'

# Only shown to someone who keeps a gym log, or put in by the script.
ENGLISH_ONLY = {
    "Training week", "Next up", "Gym days this week", "Gym lifts", "In words", "Checks from the last import", "0", ".",
    "Biggest lifts first. The number on the right is the most you could likely lift once, estimated from your best set.",
}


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

    def test_the_sentences_put_together_from_parts(self):
        for moved in ("same as", "down {change} from", "up {change} from"):
            for since in ("yesterday", "{since}"):
                self.assertIn(f"{{weight}}, {moved} {since}", turkish())

    def test_the_same_blanks_on_both_sides(self):
        for english, other in turkish().items():
            self.assertEqual(sorted(re.findall(r"\{\w+\}", english)), sorted(re.findall(r"\{\w+\}", other)), english)


if __name__ == "__main__":
    unittest.main()
