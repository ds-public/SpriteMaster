"""J05 色表記 #AARRGGBB と、formatVersion 1（#RRGGBBAA）からの変換。"""

import json

import numpy as np
import pytest

from sprite_master.adapters import generations as gen
from sprite_master.adapters.json_io import parse_json
from sprite_master.adapters.migration import migrate
from sprite_master.adapters.storage import Storage
from sprite_master.adapters.workspace import checked, upgraded
from sprite_master.application.editing import apply, open_session
from sprite_master.core import colors
from sprite_master.core.model import Problem
from sprite_master.core.rendering import draw
from sprite_master.core.scene import Scene
from test_p1 import cli
from test_p2 import ops, work
from test_p8_files import build

PALETTE = dict(type="Palette", formatVersion=1, maxColors=4, colors=[
    dict(name="#FF000080", color="#FF000080"), dict(name="空", color="#12345600")])


def dump(obj):
    return (json.dumps(obj, ensure_ascii=False, indent="\t")+"\n").encode()


@pytest.fixture
def old(work):
    """Mini を版 1 の表記で保存し直し、色のキー、色と同じ形の名前とイベント値、パレットを加える。"""
    path = work/"Mini/Mini.json"
    doc = json.loads(path.read_bytes())
    doc["formatVersion"] = 1
    doc["elements"][0]["color"] = "#ff408080"
    path.write_bytes(dump(doc))
    (work/"Mini/Animations").mkdir(exist_ok=True)
    (work/"Mini/Animations/Fade.json").write_bytes(dump(dict(
        type="Animation", formatVersion=1,
        tracks=[dict(elementId="Dot", color=[dict(frame=0, value="#FF000080"), dict(frame=10, value="#0000FF40")])],
        events=[dict(frame=0, name="#FF000080", value="#FF000080")])))
    (work/"Mini/Editor.json").write_bytes(dump(dict(type="Editor", formatVersion=1, palette=dict(name="Old", mode="None"))))
    (work/"Palettes").mkdir()
    (work/"Palettes/Old.json").write_bytes(dump(PALETTE))
    return work


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and ".SpriteMaster" not in p.parts}


def test_notation():
    for text in ("#FF123456", "#123456", "#ff123456"):
        assert colors.rgba(text).tolist() == [0x12, 0x34, 0x56, 0xFF] and colors.canonical(text) == "#FF123456"
    assert colors.rgba("#80FF4020").tolist() == [255, 64, 32, 128]
    assert colors.hex_color([255, 64, 32, 128]) == "#80FF4020"
    assert colors.opaque("#80FF4020") == "#FF4020"
    assert colors.transparent("#00FFFFFF") and not colors.transparent("#FFFF00") and not colors.transparent("#FFFFFF00")
    for text in ("", "FF123456", "#12345", "#1234567", "#123456789", "#GG123456", "#123456\n", "#FFF"):
        assert not colors.valid(text)
        with pytest.raises(Problem):
            colors.rgba(text)


def test_inputs(work):
    """CLI の各入力は 6 桁を受け付け、出力と保存は必ず大文字 8 桁にする。"""
    fill = dict(type="Rectangle", image="Dot", x=0, y=0, width=8, height=8, filled=True, color="#ff8040")
    cli(work, "apply", "Mini", "--input", "-", raw=ops(
        fill, dict(type="DrawPixelMap", image="Dot", colors={"a": "#102030", "b": "#80102030"}, rows=["ab"]),
        dict(type="SetElement", elementId="Dot", values=dict(color="#abcdef")),
        dict(type="CreateAnimation", animation="Fade"),
        dict(type="SetKey", animation="Fade", elementId="Dot", property="color", key=dict(frame=3, value="#00ff00")),
        dict(type="CreatePalette", palette="New", maxColors=4, colors=[dict(name="緑", color="#00ff00")])))
    table = cli(work, "pixels", "Mini", "--image", "Dot", "--rect", "0,0,3,1")
    assert table["rgba"] == [["#FF102030", "#80102030", "#FFFF8040"]]
    assert json.loads((work/"Mini/Mini.json").read_bytes())["elements"][0]["color"] == "#FFABCDEF"
    assert json.loads((work/"Mini/Animations/Fade.json").read_bytes())["tracks"][0]["color"][0]["value"] == "#FF00FF00"
    assert json.loads((work/"Palettes/New.json").read_bytes())["colors"][1]["color"] == "#FF00FF00"
    # 6 桁と 8 桁は同じ色なので、同じパレットへ重複登録できない。
    cli(work, "apply", ".", "--input", "-", status=3, raw=ops(
        dict(type="AddPaletteColor", palette="New", name="別名", color="#FF00FF00")))
    for name, value in (("A", "#102030"), ("B", "#FF102030")):
        cli(work, "render", "Mini", "--screen", "32x32", "--background", value, "--output", f"{name}.png")
    a, b = (Storage.read_png(work/f"{n}.png") for n in "AB")
    assert a[0, -1].tolist() == [0x10, 0x20, 0x30, 255] and np.array_equal(a, b)
    cli(work, "render", "Mini", "--background", "#12345", "--output", "C.png", status=2)


def test_saved_short_form(work):
    """手書きの 6 桁は正しく読み、書き換えは次の保存まで行わない。"""
    path = work/"Mini/Mini.json"
    path.write_bytes(path.read_bytes().replace(b'"#FFFFFFFF"', b'"#abcdef"'))
    raw = path.read_bytes()
    assert Storage(work).read("Mini").nodes["Dot"]["color"] == "#FFABCDEF" and path.read_bytes() == raw
    apply(Storage(work), "Mini", ops(dict(type="Normalize")), {})
    assert json.loads(path.read_bytes())["elements"][0]["color"] == "#FFABCDEF"


def test_read_old(old):
    before = snapshot(old)
    store = Storage(old)
    doc = store.read("Mini")
    assert doc.nodes["Dot"]["color"] == "#80FF4080" and doc.definition["formatVersion"] == 2
    anim = doc.animations["Fade"]
    assert [k["value"] for k in anim["tracks"][0]["color"]] == ["#80FF0000", "#400000FF"]
    assert anim["events"] == [dict(frame=0, name="#FF000080", value="#FF000080")]
    assert doc.palettes["Old"]["colors"] == [
        dict(name="空", color="#00000000"), dict(name="", color="#80FF0000"), *[dict(name="", color="#00000000")]*2]
    warned = cli(old, "info", "Mini")
    assert warned["formatVersion"] == 2
    assert [code for code, _ in store.inspect("Mini", {})] == ["OUTDATED_FORMAT"]*3
    assert not open_session(store, "Mini").dirty
    assert snapshot(old) == before


def test_save_upgrades_changed_files_only(old):
    cli(old, "apply", "Mini", "--input", "-", raw=ops(dict(type="SetElement", elementId="Dot", values=dict(rotation=5))))
    saved = json.loads((old/"Mini/Mini.json").read_bytes())
    assert saved["formatVersion"] == 2 and saved["elements"][0]["color"] == "#80FF4080"
    assert json.loads((old/"Mini/Animations/Fade.json").read_bytes())["formatVersion"] == 1
    assert Storage(old).read("Mini").animations["Fade"]["tracks"][0]["color"][0]["value"] == "#80FF0000"


def test_old_operations_are_refused(work):
    before = snapshot(work)
    raw = ops(dict(type="SetPixel", image="Dot", x=0, y=0, color="#FF0000FF")).replace(b'"formatVersion": 2', b'"formatVersion": 1')
    with pytest.raises(Problem) as exc:
        apply(Storage(work), "Mini", raw, {})
    assert exc.value.code == "UNSUPPORTED_FORMAT_VERSION" and exc.value.status == 3
    cli(work, "apply", "Mini", "--input", "-", raw=raw, status=3)
    assert snapshot(work) == before


@pytest.mark.parametrize("change", [dict(formatVersion=3), dict(formatVersion=True), dict(formatVersion=1, short=True)])
def test_invalid_versions(old, change):
    data = json.loads((old/"Mini/Mini.json").read_bytes())
    data["formatVersion"] = change["formatVersion"]
    if "short" in change:
        data["elements"][0]["color"] = "#FF4080"
    with pytest.raises(Problem):
        checked(dump(data), "CompositeSprite")


def test_generations(old):
    """版 1 のバックアップと自動保存は、変換後の制作データにも正しい色で戻せる。"""
    store = Storage(old)
    expected = store.read("Mini").nodes["Dot"]["color"]
    tokens = [("restore", gen.capture(old, "Mini")), ("recover", gen.capture(old, "Mini", auto=True))]
    migrate(store)
    for name, token in tokens:
        cli(old, "apply", "Mini", "--input", "-", raw=ops(
            dict(type="SetElement", elementId="Dot", values=dict(color="#FF00FF00"))))
        cli(old, name, "Mini", "--id", token, "--confirm")
        assert store.read("Mini").nodes["Dot"]["color"] == expected


def test_migrate(old):
    build(old)
    fire = old/"Fire/Fire.json"
    # 版 1 のパーティクルを作るため、並べ替えの逆変換を掛ける。
    fire.write_bytes(dump(colors.rewrite(parse_json(fire.read_bytes()), lambda c: "#"+c[3:]+c[1:3])
                          | dict(formatVersion=1)))
    store = Storage(old)
    before, files = {t: store.read(t) for t in ("Mini", "Fire")}, snapshot(old)
    plan = cli(old, "migrate", "--dry-run")
    assert plan["changed"] and not plan["committed"] and snapshot(old) == files
    result = cli(old, "migrate")
    assert result["committed"] and result["modifiedFiles"] == plan["modifiedFiles"]
    assert sorted(result["modifiedFiles"]) == sorted(
        ["Fire/Fire.json", "Mini/Mini.json", "Mini/Animations/Fade.json", "Palettes/Old.json"])
    after = snapshot(old)
    assert {k for k in after if after[k] != files.get(k)} == set(result["modifiedFiles"])
    for target, doc in before.items():
        now = store.read(target)
        assert (now.definition, now.animations, now.palettes) == (doc.definition, doc.animations, doc.palettes)
        assert gen.listing(old, target)[0]["kind"] == "Backup"
    copies = [p.read_bytes() for p in old.glob(".SpriteMaster/Backups/*/Palettes/Old.json")]
    assert copies == [files["Palettes/Old.json"]]
    again = cli(old, "migrate")
    assert not again["changed"] and not again["committed"] and snapshot(old) == after
    cli(old, "migrate", "Mini", status=2)


def test_migrate_checks_everything_first(old):
    (old/"Tree/Tree.json").write_bytes(b'{"type":"CompositeSprite","formatVersion":1}')
    before = snapshot(old)
    cli(old, "migrate", status=3)
    assert snapshot(old) == before


@pytest.mark.parametrize("fmt", ["elements", "atlas"])
def test_export(old, fmt):
    """版 1 から出力しても成果物はすべて版 2。以前に出力した版 1 のアトラスも取り込める。"""
    (old/"Mini/Elements/Dot.png").write_bytes((old/"Pair/Elements/Glove.png").read_bytes())
    args = "export", "Mini", "--format", fmt, "--output", str(old/"Build/Mini"), "--verify"
    cli(old, *args)
    for path in ("Mini.json", "Animations/Fade.json"):
        data = json.loads((old/"Build/Mini"/path).read_bytes())
        assert data["formatVersion"] == 2
    assert data["tracks"][0]["color"][0]["value"] == "#80FF0000"
    if fmt == "atlas":
        for path in ("Mini.json", "Animations/Fade.json"):
            target = old/"Build/Mini"/path
            target.write_bytes(dump(colors.rewrite(json.loads(target.read_bytes()), lambda c: "#"+c[3:]+c[1:3])
                                    | dict(formatVersion=1)))
        cli(old, "import", "Back", "--atlas", str(old/"Build/Mini/Mini.json"))
        source, back = (Storage(old).read(n) for n in ("Mini", "Back"))
        assert source.definition == back.definition and source.animations == back.animations
        assert json.loads((old/"Back/Animations/Fade.json").read_bytes())["formatVersion"] == 2
        np.testing.assert_array_equal(*(draw(Scene(d, 32, 32)) for d in (source, back)))


def test_upgraded_keeps_current_bytes(work):
    raw = (work/"Mini/Mini.json").read_bytes()
    assert upgraded(raw, "CompositeSprite") is raw


def test_gui(old, qtbot):
    from sprite_master.gui.panels import Swatches
    from sprite_master.gui.window import Window
    with Storage(old).editor() as storage:
        win = Window(storage)
        qtbot.addWidget(win, before_close_func=lambda w: setattr(w, "session", None))
        assert win.load("Mini") and "旧形式" in win.statusBar().currentMessage()
        assert win.inspector.color.text() == "#80FF4080" and not win.session.dirty
        for text, pen in (("#102030", "#FF102030"), ("#80102030", "#80102030"), ("#bad", "#80102030")):
            win.color.setText(text)
            win.set_color()
            assert win.canvas.pen == pen
        win.show_palettes()
        dialog = win.palette_window
        dialog.reload("Old")
        dialog.hex.setText("#80102030")
        dialog.from_hex()
        assert dialog.hex.text() == "#80FF0000" and "確定できない入力" in dialog.report.text()     # 編集画面が #bad のまま
        win.cancel()
        dialog.hex.setText("#80102030")
        dialog.from_hex()
        assert [spin.value() for spin, _ in dialog.values[:4]] == [0x10, 0x20, 0x30, 0x80]
        assert dialog.hex.text() == "#80102030"
        dialog.undo.click()                 # 未保存のまま閉じて、確認画面を出さないようにする
        assert not dialog.shared.dirty
        dialog.close()
    grid = Swatches(lambda c: None)
    qtbot.addWidget(grid)
    grid.resize(200, 46)
    grid.populate([("赤", "#FFFF0000")], 4)
    assert grid.grab().toImage().pixelColor(5, 5).getRgb() == (255, 0, 0, 255)
