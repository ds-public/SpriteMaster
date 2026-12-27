"""J01 と試験対応表の照合。"""

import re
from collections import Counter
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from PIL import Image

from sprite_master.adapters.json_io import SCHEMA_DIR, SCHEMA_NAMES, load_schema, parse_json

DOCS = Path(__file__).resolve().parents[2] / "documents"


def examples():
    """文書内での位置を失敗時のテスト名に含める。"""
    for path in sorted(DOCS.rglob("*.md")):
        text = path.read_text("utf-8")
        for match in re.finditer(r"^```json\s+(.*?)```", text, re.M | re.S):
            where = f"{path.name}-{text.count(chr(10), 0, match.start()) + 1}"
            obj = parse_json(match[1].encode())
            yield where, obj.get("type", "CommandResult"), obj
    # LastExport は個人設定内の一項目だけを検証する。
    yield "Settings.lastExports", "LastExport", {
        "output": "Game/Mini", "format": "Elements", "usedOnly": True, "animations": "All",
    }


CASES = list(examples())


@pytest.mark.parametrize("where,name,obj", CASES, ids=[c[0] for c in CASES])
def test_j01(where, name, obj):
    schema = load_schema(name)
    validator = Draft202012Validator(schema)
    validator.validate(obj)
    for key in schema["required"]:
        bad = obj.copy()
        del bad[key]
        assert any(e.validator == "required" for e in validator.iter_errors(bad)), key
    for key, value in [("type", "Other"), ("formatVersion", 99), ("unknown", True)]:
        if key in obj or key == "unknown":
            assert not validator.is_valid({**obj, key: value}), key
    assert not validator.is_valid([])


@pytest.mark.parametrize("raw", [
    b'{"a":{"x":0,"x":1}}', b'{"x":NaN}', b'Infinity', b'-Infinity',
    b'1e999', b'\xef\xbb\xbf{}', b'{"x":1,}', b'"\xff"', b'/* comment */{}',
])
def test_strict_input(raw):
    with pytest.raises(ValueError):
        parse_json(raw)


def test_matrix():
    assert {f.name.split(".")[0] for f in SCHEMA_DIR.glob("*.schema.json")} == set(SCHEMA_NAMES)
    assert {name for _, name, _ in CASES} == set(SCHEMA_NAMES)
    commands = load_schema("CommandResult")["then"]["properties"]["command"]["enum"]
    ops = load_schema("Operations")["properties"]["operations"]["items"]["oneOf"]
    groups = {
        "JSON": SCHEMA_NAMES, "CLI": commands,
        "OP": [item["$ref"].split("/")[-1] for item in ops],
        "Ease": load_schema("Animation")["$defs"]["ease"]["enum"],
    }
    expected = [
        (kind, name, f"{kind}-{name}-{case}")
        for kind, names in groups.items() for name in names
        for case in (["境界"] if kind == "Ease" else ["OK", "NG"])
    ]
    rows = (DOCS / "12-TestMatrix.md").read_text("utf-8").splitlines()[6:]
    ids = re.findall(r"^(?:\| |### )([A-Z]\d\d)\s", (DOCS / "11-TestPlan.md").read_text("utf-8"), re.M)
    actual = []
    for row in rows:
        kind, name, code, focus, stage, state = row.strip("|").strip().split(" | ")
        assert focus in ids and re.fullmatch("P[0-8]", stage)
        actual.append((kind, name, code))
    assert Counter(actual) == Counter(expected)
    assert len({r[2] for r in actual}) == len(actual)


def test_mini_input():
    root = Path(__file__).parent / "Reference" / "Mini"
    sprite = parse_json((root / "Mini.json").read_bytes())
    Draft202012Validator(load_schema("CompositeSprite")).validate(sprite)
    element, = sprite["elements"]
    with Image.open(root / "Elements" / (element["image"] + ".png")) as image:
        assert image.mode == "RGBA" and image.size == (8, 8)
        assert image.tobytes() == bytes(256)
    assert element["anchor"] == element["pivot"] == element["position"] == {"x": 0, "y": 0}
    assert element["size"] == {"width": 8, "height": 8}
    assert element["color"] == "#FFFFFFFF" and element["visible"]
    assert element["rotation"] == 0 and element["scale"] == 1
    assert not element["flipX"] and not element["flipY"]
