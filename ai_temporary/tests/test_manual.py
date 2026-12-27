"""付属のページのリンクと、リリースノートの書き方を確認する。"""

from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.parse import unquote

import pytest

from sprite_master import __version__

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT/"ReleaseNote/index.html"
PAGES = [*sorted((ROOT/"Manual").glob("*.html")), NOTE]


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.links, self.ids = [], set()
        self.feed(path.read_text("utf8"))

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        self.links += [values[key] for key in ("href", "src") if key in values]
        self.ids.add(values.get("id"))


@pytest.mark.parametrize("path", PAGES, ids=lambda path: path.stem)
def test_links(path):
    for link in Page(path).links:
        if link.startswith("https://"):
            continue
        name, _, anchor = unquote(link).partition("#")
        target = path.parent/name if name else path
        assert target.is_file(), link
        assert not anchor or anchor in Page(target).ids, link


def test_readme_links():
    text = (ROOT/"README.md").read_text("utf8")
    for link in re.findall(r"\]\(([^)]+)\)", text):
        assert link.startswith("https://") or (ROOT/link).is_file(), link


@pytest.mark.parametrize("path", sorted((ROOT/"documents").rglob("*.md")), ids=lambda path: path.stem)
def test_document_links(path):
    for link in re.findall(r"\]\(([^)]+)\)", path.read_text("utf8")):
        name = unquote(link).partition("#")[0]
        assert link.startswith("https://") or not name or (path.parent/name).exists(), link


def test_release_note():
    text = NOTE.read_text("utf8")
    assert re.findall(r"<h2>Version ([^<]+)</h2>", text)[0] == __version__
    dates = [datetime.strptime(value, "%Y/%m/%d") for value in re.findall(r"<time[^>]*>([^<]+)</time>", text)]
    assert dates and dates == sorted(dates, reverse=True)
