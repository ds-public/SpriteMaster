"""0 番の透明色と、使えない色の規則を確認する。"""

from dataclasses import replace
import json

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
import pytest

from sprite_master.adapters.storage import Storage
from sprite_master.application.shared import Shared, difference
from sprite_master.core.model import Problem, color_at
from sprite_master.core.palettes import CLEAR, clashes, complete, palette_hash
from sprite_master.core.structure import edit
from sprite_master.gui.panels import Swatches
from test_p2 import fixture, ops, work
from test_p3 import BIND, BLACK, BLUE, CREATE, PINK, RED, WHITE, cli, paint
from test_p3_gui import window

BLANK = dict(name="", color=CLEAR)
SLOT = dict(palette="BW")


def yes(_):
    return True


def change(doc, kind, **values):
    return edit(doc, dict(SLOT, type=kind, **values), None, [])[0]


def slots(doc, name="BW"):
    return [e["color"] for e in doc.palettes[name]["colors"]]


@pytest.fixture
def doc():
    return edit(fixture("Mini"), CREATE, None, [])[0]          # 1 番が黒、2 番が白


def test_complete():
    fresh = edit(fixture("Mini"), dict(type="CreatePalette", palette="New", maxColors=64), None, [])[0]
    assert fresh.palettes["New"]["colors"] == [BLANK]*64
    # 透明色が途中にある以前の定義は、0 番へ移す
    moved = complete(dict(maxColors=4, colors=[dict(name="a", color=RED), dict(name="透明", color="#00123456")]))
    assert moved["colors"] == [dict(name="透明", color=CLEAR), dict(name="a", color=RED), BLANK, BLANK]
    assert complete(moved) == moved == complete(moved, grow=True)
    with pytest.raises(Problem, match="5 色"):
        edit(fixture("Mini"), dict(CREATE, colors=[dict(name="", color=f"#FF00000{i}") for i in range(4)]), None, [])


def test_old_full_palettes_keep_colors(work):
    folder = work/"Palettes"
    folder.mkdir()
    for limit in (4, 256):
        entries = [dict(name=f"n{i}", color=f"#FF0000{i:02X}") for i in range(limit)]
        (folder/f"P{limit}.json").write_text(json.dumps(dict(type="Palette", formatVersion=2, maxColors=limit, colors=entries)))
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    store = Storage(work)
    found = store.palettes()
    assert found["P4"]["maxColors"] == 16 and [e["name"] for e in found["P4"]["colors"][:5]] == ["", "n0", "n1", "n2", "n3"]
    assert len(found["P256"]["colors"]) == 256 and found["P256"]["colors"][-1]["name"] == "n254"
    notes = "\n".join(store.palette_notes())
    assert "4 色から 16 色" in notes and "#FF0000FF" in notes
    assert before == {p.name: p.read_bytes() for p in folder.iterdir()}
    apply = "apply", "Mini", "--input", "-"
    cli(work, *apply, raw=ops(dict(type="SetPaletteBinding", palette="P4")))
    assert "PALETTE_ADJUSTED" in [code for code, _ in store.inspect("Mini", {})]


def test_clashes(doc):
    doc = change(doc, "SetPaletteColor", colorIndex=3, color=BLACK)
    assert clashes(doc.palettes["BW"]["colors"]) == {3: "1 番と同じ色です"}
    # 並べ替えると、前にある方だけが使える
    doc = change(doc, "ReorderPaletteColor", name="0", index=3)
    assert slots(doc) == [CLEAR, BLACK, WHITE, BLACK] and doc.palettes["BW"]["colors"][3]["name"] == "0"
    assert list(clashes(doc.palettes["BW"]["colors"])) == [3]
    doc = change(doc, "SetPaletteColor", colorIndex=1, color="#00FFFFFF")
    assert clashes(doc.palettes["BW"]["colors"]) == {1: "透明色は 0 番だけが使えます"}


def test_operations(doc):
    doc = change(doc, "ReorderPaletteColor", name="0", index=2)
    assert slots(doc) == [CLEAR, WHITE, BLACK, CLEAR]
    doc = change(doc, "RemovePaletteColor", name="1")
    assert doc.palettes["BW"]["colors"][1] == BLANK
    doc = change(doc, "AddPaletteColor", color=RED)
    assert slots(doc) == [CLEAR, RED, BLACK, CLEAR]
    # 無名の色は #AARRGGBB か #RRGGBB で指せる
    doc = change(doc, "RenamePaletteColor", name="#ff0000", newName="赤")
    assert doc.palettes["BW"]["colors"][1] == dict(name="赤", color=RED)
    doc = change(doc, "RenamePaletteColor", name="赤", newName="")
    doc = change(doc, "RenamePaletteColor", colorIndex=1, newName=RED)
    assert doc.palettes["BW"]["colors"][1]["name"] == ""
    for kind, values in (("SetPaletteColor", dict(colorIndex=0, color=RED)), ("RemovePaletteColor", dict(name=CLEAR)),
                         ("ReorderPaletteColor", dict(colorIndex=1, index=0)), ("ReorderPaletteColor", dict(colorIndex=0, index=1)),
                         ("ReorderPaletteColor", dict(colorIndex=1, index=4)), ("RenamePaletteColor", dict(colorIndex=4, newName="x")),
                         ("RenamePaletteColor", dict(colorIndex=1, newName="0")), ("RenamePaletteColor", dict(colorIndex=1, newName=BLUE)),
                         ("RenamePaletteColor", dict(colorIndex=1, newName=" ")), ("AddPaletteColor", dict(color=RED))):
        with pytest.raises(Problem):
            change(doc, kind, **values)
    full = change(doc, "AddPaletteColor", color=BLUE)
    with pytest.raises(Problem, match="空きがありません"):
        change(full, "AddPaletteColor", color=PINK)


def test_limit(doc):
    grown = change(doc, "SetPaletteLimit", maxColors=16)
    assert len(slots(grown)) == 16 and change(grown, "SetPaletteLimit", maxColors=4).palettes == doc.palettes
    for values in (dict(type="SetPaletteColor", color="#00000001"), dict(type="RenamePaletteColor", newName="遠い")):
        far = edit(grown, dict(SLOT, colorIndex=9, **values), None, [])[0]
        with pytest.raises(Problem, match="1 色が外れます.*9 番"):
            change(far, "SetPaletteLimit", maxColors=4)


def test_unusable_colors_cannot_be_drawn(doc):
    doc = change(doc, "SetPaletteColor", colorIndex=3, color=BLACK)
    doc = change(doc, "RenamePaletteColor", colorIndex=3, newName="影")
    for values in (dict(type="DrawIndexedMap", indices=[[3]]), dict(type="DrawPixelMap", colors=dict(A="影"), rows=["A"])):
        with pytest.raises(Problem, match="3 番は使えない色です"):
            edit(doc, dict(SLOT, image="Dot", **values), None, [])
    drawn = edit(doc, dict(SLOT, type="DrawIndexedMap", image="Dot", indices=[[0, 1, 2]]), None, [])[0]
    assert [color_at(drawn.images["Dot"], x, 0) for x in range(3)] == [CLEAR, BLACK, WHITE]
    # 使えない透明色を、近似色の候補にしない
    bound = edit(edit(fixture("Mini"), dict(type="CreatePalette", palette="BW", maxColors=4), None, [])[0], BIND, None, [])[0]
    assert color_at(paint(bound, "SetPixel", x=0, y=0, color=RED).images["Dot"], 0, 0) == RED


def test_cli_lists_usable_colors(work):
    colors = [dict(name="", color=RED), dict(name="影", color=RED), dict(name="青", color=BLUE)]
    cli(work, "apply", ".", "--input", "-", raw=ops(dict(CREATE, colors=colors)))
    found = cli(work, "palette", "BW")
    assert found["usableColors"] == [dict(index=0, name=CLEAR, color=CLEAR), dict(index=1, name=RED, color=RED),
                                     dict(index=3, name="青", color=BLUE)]
    assert found["palette"]["colors"][2] == dict(name="影", color=RED)
    assert found["paletteHash"] == palette_hash(json.loads((work/"Palettes/BW.json").read_bytes()))


def test_extract(doc):
    image = doc.images["Dot"].copy()
    for x, value in enumerate((255, 200, 150, 100)):
        image[x, :x+1] = (value, 0, 0, 255)
    doc = replace(doc, images=doc.images | dict(Dot=image))
    ctx = {}
    made = edit(doc, dict(type="ExtractPalette", palette="Used", image="Dot", maxColors=4), None, [], ctx)[0]
    assert slots(made, "Used") == [CLEAR, "#FF640000", "#FF960000", "#FFC80000"] and ctx["warnings"] == ["1 色を省略しました"]
    assert not any(e["name"] for e in made.palettes["Used"]["colors"])


def test_difference_restores_everything(work):
    """名前の交換、0 番の名前、色数の増減も、操作の列で元に戻せる。"""
    a = complete(dict(type="Palette", formatVersion=2, maxColors=16, colors=[
        dict(name="透明", color=CLEAR), dict(name="甲", color=RED), dict(name="乙", color=BLUE), BLANK, BLANK, dict(name="", color=PINK)]))
    b = complete(dict(a, maxColors=4, colors=[BLANK, dict(name="乙", color=RED), dict(name="甲", color=BLACK), dict(name="", color=BLACK)]))
    with Storage(work).editor() as store:
        shared = Shared(store, [])
        shared.load()
        for old, new in ((a, b), (b, a)):
            shared.current = dict(BW=old)
            assert shared.evaluate(difference(dict(BW=old), dict(BW=new)))[0] == dict(BW=new)


@pytest.fixture
def screen(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show_palettes()
        dialog = win.palette_window
        assert dialog.shared.execute([CREATE], yes)
        dialog.reload("BW")
        yield win, dialog
        dialog.hide()


def drag(grid, source, target):
    spot = lambda i: grid.box(i).center()
    QTest.mousePress(grid, Qt.MouseButton.LeftButton, pos=spot(source))
    QTest.mouseMove(grid, spot(source)+QPoint(2, 2))
    QTest.mouseMove(grid, spot(target))
    QTest.mouseRelease(grid, Qt.MouseButton.LeftButton, pos=spot(target))


def test_edit_in_place(screen, qtbot):
    win, dialog = screen
    colors = lambda: [e["color"] for e in dialog.shared.current["BW"]["colors"]]
    QTest.mouseClick(dialog.grid, Qt.MouseButton.LeftButton, pos=dialog.grid.box(1).center())
    assert dialog.index == 1 and win.canvas.pen == BLACK
    steps = len(dialog.shared.undo)
    for red in (10, 20, 30):
        dialog.values[0][0].setValue(red)
    # 確定を待たずに、見本と升目に出る
    assert dialog.sample.color == dialog.grid.entries[1]["color"] == "#FF1E0000" and colors()[1] == BLACK
    qtbot.waitUntil(lambda: colors()[1] == "#FF1E0000", timeout=2000)
    assert len(dialog.shared.undo) == steps+1 and win.canvas.pen == "#FF1E0000"
    dialog.undo.click()
    assert colors()[1] == BLACK and dialog.sample.color == BLACK
    dialog.redo.click()
    assert colors()[1] == "#FF1E0000"
    # 同じ色にすると、後ろの色が使えなくなる
    dialog.select(3)
    pen = win.canvas.pen
    assert dialog.grid.bad and "0 番だけ" in dialog.problem.text() and not dialog.problem.property("hint") and win.canvas.pen == pen
    dialog.values[1][0].setValue(5)         # 未使用の枠は、色を動かすと不透明になる
    assert dialog.hex.text() == "#FF000500" and dialog.values[3][0].value() == 255
    dialog.hex.setText("#1E0000")
    dialog.from_hex()
    assert dialog.grid.bad == {3: "1 番と同じ色です"} and dialog.sample.bad and "1 番と同じ" in dialog.problem.text()
    assert "使えません" in dialog.grid.explain(3)
    dialog.hex.setText("#80FF0000")
    dialog.from_hex()
    assert not dialog.grid.bad and "ドラッグ" in dialog.problem.text() and dialog.problem.property("hint")
    # 確定を待っている色も、保存に含める
    dialog.values[1][0].setValue(9)
    assert win.save_project() and win.storage.palettes()["BW"]["colors"][3]["color"] == "#80FF0900"
    QTest.keyClick(dialog.grid, Qt.Key.Key_Delete)
    assert dialog.shared.current["BW"]["colors"][3] == BLANK and not dialog.remove.isEnabled()


def test_sliders_keep_width(screen, qtbot):
    """色数を変えても、升目が右側の操作を押しつぶさない。"""
    _, dialog = screen
    for limit in ("4", "16", "64", "256"):
        dialog.limit.setCurrentText(limit)
        dialog.change("SetPaletteLimit")
        qtbot.waitUntil(lambda: dialog.width() >= dialog.minimumSizeHint().width(), timeout=1000)
        assert all(slider.width() >= 180 for _, slider in dialog.values)
    dialog.select(3)
    assert "3 番" in dialog.number.text()


def test_first_color_is_fixed(screen):
    win, dialog = screen
    before = dialog.shared.current
    dialog.select(0)
    assert win.canvas.pen == CLEAR and "固定" in dialog.problem.text()
    assert not any(w.isEnabled() for w in (dialog.name, dialog.hex, dialog.remove, dialog.values[0][0], dialog.values[0][1]))
    QTest.keyClick(dialog.grid, Qt.Key.Key_Delete)
    drag(dialog.grid, 0, 2)
    drag(dialog.grid, 2, 0)
    assert dialog.shared.current == before


def test_names(screen):
    _, dialog = screen
    names = lambda: [e["name"] for e in dialog.shared.current["BW"]["colors"]]
    dialog.select(1)
    for text in ("1", BLUE):
        dialog.name.setText(text)
        dialog.name.editingFinished.emit()
        assert names()[1] == "0" and not dialog.problem.property("hint") and dialog.name.text() == text
    for text, saved in ((" 黒 ", "黒"), ("", "")):
        dialog.name.setText(text)
        dialog.name.editingFinished.emit()
        assert names()[1] == saved and dialog.problem.property("hint")


def test_drag_swaps(screen):
    _, dialog = screen
    drag(dialog.grid, 1, 2)
    assert [e["name"] for e in dialog.shared.current["BW"]["colors"]] == ["", "1", "0", ""] and dialog.index == 2
    dialog.undo.click()
    assert [e["name"] for e in dialog.shared.current["BW"]["colors"]] == ["", "0", "1", ""]
    before = dialog.shared.current
    drag(dialog.grid, 1, 1)
    assert dialog.shared.current == before


def test_report_skips_unrelated_folders(screen, work):
    win, dialog = screen
    (work/"Notes").mkdir()
    (work/"Notes/Notes.json").write_text('{"title": "memo"}')
    win.operate(BIND)
    dialog.change("undo")
    dialog.change("redo")
    assert "判別" not in dialog.report.text()
    win.operate(dict(BIND, mode="None"))
    win.operate(dict(type="SetPixel", image="Dot", x=0, y=0, color=RED))
    dialog.select(3)
    dialog.hex.setText(PINK)
    dialog.from_hex()
    assert dialog.report.text() == "パレット外の色\nMini 1 件  Dot"
    with pytest.raises(Problem) as exc:
        Storage(work).read("Notes")
    assert "null" not in str(exc.value)


def test_canvas_colors(qtbot):
    """使えない色は選べない。半透明の色は市松模様に重ね、× は 2 色で描く。"""
    picked = []
    grid = Swatches(picked.append)
    qtbot.addWidget(grid)
    grid.resize(200, 46)
    grid.populate([("", CLEAR), ("", PINK), ("", RED), ("影", RED)], 4, {3: "2 番と同じ色です"})
    w, h = grid.cell()
    for i in range(4):
        QTest.mouseClick(grid, Qt.MouseButton.LeftButton, pos=QPoint(i % 2*w+w//2, i//2*h+h//2))
    assert picked == [CLEAR, PINK, RED]
    image = grid.grab().toImage()
    tones = lambda i: {image.pixelColor(i % 2*w+x, i//2*h+y).name() for x in range(w-1) for y in range(h-1)}
    assert len(tones(0)) == 2 and len(tones(1)) == 2 and "#ff0000" not in tones(1)
    assert tones(2) == {"#ff0000"}
    light = [int(tone[3:5], 16) for tone in tones(3)]       # 赤の上なので、緑の成分で明暗を比べる
    assert "#ff0000" in tones(3) and max(light) > 200 and any(tone[1:3] < "40" for tone in tones(3))


def test_quantize_asks_before_changing(work, qtbot, monkeypatch):
    """画素が変わる減色は、確認画面を出してから行う。"""
    from PySide6.QtWidgets import QMessageBox
    from sprite_master.gui import tools
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.project.load()
        win.project.execute([CREATE], yes)
        win.operate(dict(type="SetPixel", image="Dot", x=0, y=0, color=RED))
        answers, asked = iter(["BW", "なし"]), []
        monkeypatch.setattr(tools, "ask", lambda *_: next(answers))
        monkeypatch.setattr(QMessageBox, "question", lambda *a: asked.append(a[2]) or QMessageBox.StandardButton.Yes)
        win.image_action("QuantizeImage")
        assert "BW  3 色" in asked[0] and color_at(win.session.pixels, 0, 0) in (BLACK, WHITE)


def test_binding_choices_are_japanese(work, qtbot, monkeypatch):
    from sprite_master.gui import tools
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.project.load()
        win.project.execute([CREATE], yes)
        win.refresh()
        shown = []

        def last(title, parent, values):
            shown.append((title, list(values)))
            return shown[-1][1][-1]
        monkeypatch.setattr(tools, "ask", last)
        win.image_action("SetPaletteBinding")
        assert shown[1] == ("パレット外の色", ["制限なし", "警告", "近似色"])
        assert shown[2][0] == "ディザリング" and "None" not in shown[2][1]
        assert win.session.doc.binding == dict(name="BW", mode="Nearest", dithering="FloydSteinberg")
        assert "近似色" in win.binding.currentText()
        win.project.save()
