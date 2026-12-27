"""ゲーム用データフォーマットの解説が、正式な Schema と食い違わないことを確認する。"""

from html.parser import HTMLParser
import json
from pathlib import Path
import re

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT/"Manual/format.html"
KINDS = ("CompositeSprite", "Particle", "Animation", "SpriteAtlas", "SpriteSheet")


class Codes(HTMLParser):
    """コードの断片を、JSON の例とそれ以外に分けて集める。"""

    def __init__(self):
        super().__init__()
        self.examples, self.words, self.kind = [], [], None
        self.feed(PAGE.read_text("utf8"))

    def handle_starttag(self, tag, attrs):
        if tag == "code":
            self.kind = dict(attrs).get("class", "")
            (self.examples if self.kind == "json" else self.words).append("")

    def handle_endtag(self, tag):
        if tag == "code":
            self.kind = None

    def handle_data(self, data):
        if self.kind is not None:
            (self.examples if self.kind == "json" else self.words)[-1] += data


def schema(kind):
    return json.loads((ROOT/f"sprite_master/schema/{kind}.schema.json").read_text("utf8"))


def words_of(node):
    """Schema に現れる項目名と、選択肢の文字列。"""
    if isinstance(node, list):
        return set().union(*map(words_of, node))
    if not isinstance(node, dict):
        return set()
    found = set(node.get("properties", {})) | {v for v in node.get("enum", []) if isinstance(v, str)}
    if isinstance(node.get("const"), str):
        found.add(node["const"])
    return found.union(*map(words_of, node.values()))


@pytest.mark.parametrize("kind", KINDS)
def test_every_word_is_explained(kind):
    # JSON の例だけに現れて説明がない項目も見つけるため、例は対象に含めない。
    explained = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", " ".join(Codes().words)))
    eases = set(schema("Animation")["$defs"]["ease"]["enum"])
    assert words_of(schema(kind)) - eases <= explained


def test_every_ease_is_explained():
    words = set(Codes().words)
    for name in schema("Animation")["$defs"]["ease"]["enum"]:
        prefix, family = re.fullmatch(r"(InOut|In|Out|)(.+)", name).groups()
        assert family in words and (not prefix or prefix in words), name


def test_examples_match_schema():
    examples = [json.loads(text) for text in Codes().examples]
    assert {item["type"] for item in examples} == set(KINDS)
    for item in examples:
        Draft202012Validator(schema(item["type"])).validate(item)


def test_contents_link_on_every_page():
    for page in (ROOT/"Manual").glob("*.html"):
        contents = page.read_text("utf8").split("</nav>")[0]
        assert re.search(r'<a href="format\.html"( aria-current="page")?>ゲーム用データフォーマット</a>', contents), page.name
