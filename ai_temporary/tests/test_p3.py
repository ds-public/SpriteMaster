"""P3 の固定値、CLI の正式データ、履歴と照合対象の回帰検査。"""

from dataclasses import replace
import json
import struct
import zlib

import numpy as np
import pytest

from sprite_master.adapters import workspace
from sprite_master.adapters.png_io import encode, decode
from sprite_master.adapters.storage import Storage
from sprite_master.application.editing import apply, open_session, save_session
from sprite_master.application.history import Budget
from sprite_master.application.shared import Shared
from sprite_master.application.sessions import Session
from sprite_master.core.images import IMAGE_OPS
from sprite_master.core.model import Problem, color_at
from sprite_master.core.palettes import complete, validate, palette_hash
from sprite_master.core.structure import edit
from test_p1 import cli
from test_p2 import fixture, ops, work

RED, BLUE, WHITE, BLACK = "#FFFF0000", "#FF0000FF", "#FFFFFFFF", "#FF000000"
PINK = "#80FF0000"
PAIR = [dict(name=str(i), color=c) for i, c in enumerate((BLACK, WHITE))]
CREATE = dict(type="CreatePalette", palette="BW", maxColors=4, colors=PAIR)
BIND = dict(type="SetPaletteBinding", palette="BW", mode="Nearest")
PIXEL = dict(type="SetPixel", image="Dot", x=0, y=0, color=RED)


def paint(doc, kind, **kw):
    return edit(doc, dict(type=kind, image="Dot", **kw), None, [])[0]


def test_stroke():
    s = Session(fixture("Mini"))
    s.change([dict(type="Stroke", points=[dict(x=0, y=0), dict(x=-1, y=0), dict(x=0, y=0)],
                   color=PINK, image="Dot", size=7, blend=True)], None)
    expected = np.zeros((8, 8, 4), np.uint8)
    expected[:4, :4] = [255, 0, 0, 128]
    np.testing.assert_array_equal(s.pixels, expected)
    assert s.budget.used == 128
    s.history()
    assert not s.dirty
    for rev in (False, True):
        for u, v in ((2, 1), (1, 2), (0, 0)):
            points = [(0, 0), (u, v)]
            (x, y), (a, b) = points[::-1] if rev else points
            result = paint(s.doc, "Line", x1=x, y1=y, x2=a, y2=b, color=RED)
            actual = set(zip(*np.nonzero(result.images["Dot"][..., 3].T)))
            assert actual == set(points + ([(1, 1)] if u else []))


def test_approved():
    doc = fixture("Mini")
    circle = paint(doc, "Ellipse", x=0, y=0, width=6, height=6, filled=True, color=RED)
    expected = np.zeros((8, 8), bool)
    expected[:6, :6] = True
    expected[[0, 0, 5, 5], [0, 5, 0, 5]] = False
    np.testing.assert_array_equal(circle.images["Dot"][..., 3], expected*255)
    rect = dict(x=0, y=0, width=3, height=2)
    gradient = paint(doc, "Gradient", rect=rect, startColor=BLACK, endColor=WHITE, axis="X")
    assert gradient.images["Dot"][0, :3, 0].tolist() == [0, 128, 255]
    data = paint(doc, "DrawPixelMap", colors={c: f"#FF0{i}0000" for i, c in enumerate("ABCDEF", 1)},
                 rows=["ABC", "DEF"])
    rotated = paint(data, "RotateRegion", degrees=90, rect=rect)
    assert rotated.images["Dot"][:3, :2, 0].tolist() == [[3, 6], [2, 5], [1, 4]]
    gray = paint(doc, "Rectangle", x=0, y=0, width=2, height=2, filled=True, color="#FF808080")
    gray = edit(gray, CREATE, None, [])[0]
    for method in ("Bayer2x2", "FloydSteinberg"):
        reduced = paint(gray, "QuantizeImage", palette="BW", dithering=method)
        assert reduced.images["Dot"][:2, :2, 0].tolist() == [[255, 0], [0, 255]]


def test_blend():
    doc = paint(fixture("Mini"), "ClearImage", color=BLUE)
    doc = edit(doc, dict(CREATE, maxColors=16, colors=PAIR+[dict(name="赤", color=RED), dict(name="青", color=BLUE)]), None, [])[0]
    for mode in ("None", "Nearest", "Warning"):
        base = edit(doc, dict(BIND, mode=mode), None, [])[0]
        ctx = {}
        result = edit(base, dict(PIXEL, blend=True, color=PINK), None, [], ctx)[0]
        assert color_at(result.images["Dot"], 0, 0) == (RED if mode == "Nearest" else "#FF80007F")
        assert bool(ctx.get("warnings")) == (mode == "Warning")
    for end in (1, 6):
        points = [dict(x=1, y=2, color=PINK), dict(x=end, y=2, color="#800000FF")]
        result = paint(fixture("Mini"), "SetPixels", pixels=points, blend=True, mirrorX=end == 6)
        assert [color_at(result.images["Dot"], i, 2) for i in {1, end}] == ["#800000FF"]*len({1, end})
        assert np.count_nonzero(result.images["Dot"][..., 3]) == len({1, end})


def test_region():
    rect = dict(x=0, y=0, width=3, height=1)
    data = paint(fixture("Mini"), "DrawPixelMap", colors=dict(A=RED, B=BLUE, C=WHITE, D=BLACK),
                 rows=["ABCD"])
    data = edit(edit(data, CREATE, None, [])[0], BIND, None, [])[0]
    moved = paint(data, "MoveRegion", rect=rect, x=1, y=0)
    assert [color_at(moved.images["Dot"], i, 0) for i in range(4)] == ["#00000000", BLACK, BLACK, WHITE]
    raw = paint(replace(data, editor={}), "MoveRegion", rect=rect, x=1, y=0)
    np.testing.assert_array_equal(raw.images["Dot"][0, 1:4], data.images["Dot"][0, :3])
    erased = paint(data, "Erase", points=[dict(x=0, y=0)])
    assert not erased.images["Dot"][0, 0].any()
    white = paint(fixture("Mini"), "ClearImage", color=WHITE)
    marks = paint(white, "DrawPixelMap", colors=dict(A="#00FF0000", B="#00123456"),
                  rows=["AB.", "..B"], skip=".")
    filled = paint(marks, "Fill", x=0, y=0, color=RED)
    assert [color_at(filled.images["Dot"], *p) for p in [(0, 0), (1, 0), (2, 1)]] == [RED, RED, "#00123456"]


def test_limits():
    full = {str(i): complete(dict(maxColors=4, colors=PAIR)) for i in range(256)}
    validate(full)
    with pytest.raises(Problem):
        validate(full | {"new": full["0"]})
    clear = dict(name="", color="#00000000")
    for colors in [[clear, *PAIR, dict(name="0", color=BLUE)], [clear, *PAIR], [*PAIR, clear, clear],
                   [clear, *PAIR, dict(name="#FF0000FF", color=RED)], [clear, *(dict(name=str(i), color=f"#FF0{i}0000") for i in range(4))]]:
        with pytest.raises(Problem):
            validate(dict(test=dict(maxColors=4, colors=colors)))
    tie = edit(fixture("Mini"), dict(CREATE, colors=[dict(name="a", color="#FF020202"), PAIR[0]]), None, [])[0]
    result = paint(edit(tie, BIND, None, [])[0], "SetPixel", x=0, y=0, color="#FF010101")
    assert color_at(result.images["Dot"], 0, 0) == "#FF020202"


def test_history():
    budget = Budget()
    a, b = (Session(fixture("Mini"), budget) for _ in range(2))
    for x in range(3):
        a.change([dict(PIXEL, x=x)], None)
    for _ in range(3):
        a.history()
    budget.limit = 2
    budget.trim()
    for _ in range(3):
        a.history(True)
    assert a.pixels[0, :, 3].tolist() == [255, 255, 0, 0, 0, 0, 0, 0]
    budget.capacity = 16
    b.change([PIXEL], None)
    assert len(a.entries()) == len(b.entries()) == 1
    large = dict(type="ClearImage", image="Dot", color=WHITE)
    with pytest.raises(Problem):
        a.change([large], None)
    a.cancel()
    with pytest.raises(Problem):
        a.change([large, dict(PIXEL, image="missing")], None, True)
    assert len(a.entries()) == len(b.entries()) == 1
    a.change([large], None, True)
    assert not a.entries() and len(b.entries()) == 1


def test_files(work):
    storage = Storage(work)
    def run(*items, **kw):
        return apply(storage, "Mini", ops(*items), kw)
    new = dict(type="CreateImage", image="Empty", width=8, height=8, color=WHITE)
    assert run(new)["changedPixels"] == 64
    delete = dict(type="DeleteImage", image="Empty")
    for c in (WHITE, BLACK):
        with pytest.raises(Problem, match="確認"):
            run(delete, dict(new, color=c))
        result = run(delete, dict(new, color=c), confirm=True)
        assert result["changedPixels"] == (0 if c == WHITE else 64)
        assert result["committed"] == (c != WHITE)
    assert run(dict(type="RenameImage", image="Empty", newName="Next"))["changedPixels"] == 0
    assert run(dict(type="ResizeCanvas", image="Next", width=16, height=8, align="TopLeft"))["changedPixels"] == 64
    assert run(dict(delete, image="Next"), confirm=True)["changedPixels"] == 128
    assert not run(PIXEL, dict(PIXEL, color="#00000000"))["changed"]


def test_cli(work):
    raw = ops(CREATE)
    cli(work, "apply", ".", "--input", "-", raw=raw)
    assert cli(work, "palette")["palettes"] == ["BW"]
    assert cli(work, "palette", "BW")["paletteHash"] == palette_hash(complete(CREATE))
    cli(work, "palette", "Missing", status=3)
    path = work/"Input.png"
    path.write_bytes(encode(np.zeros((8, 9, 4), np.uint8)))
    before = path.read_bytes()
    args = ("import", "Mini", "--image", str(path))
    dry = cli(work, *args, "--dry-run")
    assert dry["changedPixels"] == 128
    cli(work, *args, "--expect-operation-hash", dry["operationHash"])
    assert path.read_bytes() == before
    assert cli(work, "colors", "Mini")["colors"] == [dict(color="#00000000", count=192)]
    cli(work, "colors", "Mini", "--image", "Missing", status=3)
    path.write_bytes(b"bad")
    cli(work, *args, "--expect-operation-hash", dry["operationHash"], status=6)


def test_refs(work):
    storage = Storage(work)
    with storage.editor():
        tabs = [open_session(storage, t) for t in ("Mini", "Pair", "Other/Pair")]
        manager = Shared(storage, tabs)
        manager.execute([CREATE], lambda _: True)
        assert manager.dirty and not storage.palettes()
        for tab in tabs:
            tab.change([BIND], None)
        manager.save()
        save_session(storage, tabs[0])
        tabs[0].change([dict(type="RemovePaletteBinding")], None)
        tabs[2].history()
        called = []
        rename = [dict(type="RenamePalette", palette="BW", newName="Mono")]
        manager.execute(rename, lambda paths: called.extend(paths) or False)
        assert called == ["Mini", "Pair"]
        manager.execute(rename, lambda _: True)
        assert not any(t.dirty for t in tabs)
        tabs[0].history()
        tabs[2].history(True)
        assert all(t.doc.binding["name"] == "Mono" for t in tabs)
        manager.history(False, lambda _: True)
        assert all(t.doc.binding["name"] == "BW" for t in tabs)
        with pytest.raises(Problem):
            manager.execute([dict(type="DeletePalette", palette="BW")], lambda _: True)


def test_png16():
    def chunk(k, data):
        return struct.pack(">I", len(data))+k+data+struct.pack(">I", zlib.crc32(k+data))
    raw = bytes.fromhex("89504e470d0a1a0a")+chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 16, 6, 0, 0, 0))
    raw += chunk(b"IDAT", zlib.compress(bytes.fromhex("00008100fffe7fffff")))+chunk(b"IEND", b"")
    assert decode(raw, {}, False).tolist() == [[[1, 1, 254, 255]]]
