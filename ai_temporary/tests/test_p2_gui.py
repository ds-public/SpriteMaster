"""J03、G01、G02、R06a と GUI・CLI 間の独立照合。"""

from concurrent.futures import Future
import shutil

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import pytest

from sprite_master.adapters.storage import Storage
from sprite_master.gui.window import Window
from sprite_master.gui.preview import compute
from test_p1 import cli
from test_p2 import REF, ops


@pytest.fixture
def editor(tmp_path, qtbot):
    for name in ("Tree", "Pair", "Other/Pair"):
        shutil.copytree(REF / name, tmp_path / name)
    with Storage(tmp_path).editor() as storage:
        win = Window(storage)
        qtbot.addWidget(win, before_close_func=lambda w: setattr(w, "session", None))
        win.load("Tree")
        win.show()
        qtbot.waitUntil(win.isVisible)
        qtbot.waitUntil(lambda: win.preview.cache is not None, timeout=5000)
        yield win
        win.session = None
        win.close()


def test_right_pick_on_release(editor, qtbot, monkeypatch):
    canvas = editor.canvas
    canvas.zoom_to(1)
    origin = canvas.area().topLeft()+QPoint(1, 1)
    button = Qt.MouseButton.RightButton
    samples = []
    monkeypatch.setattr("sprite_master.gui.canvas.color_at",
                        lambda pixels, x, y: samples.append((x, y)) or "#FF123456")
    qtbot.mousePress(canvas, button, pos=origin)
    assert not samples
    qtbot.mouseRelease(canvas, button, pos=origin+QPoint(9, 12))
    assert samples == [(1, 1)]
    assert canvas.pen == "#FF123456"
    qtbot.mousePress(canvas, button, pos=origin)
    qtbot.mouseRelease(canvas, button, pos=origin+QPoint(16, 0))
    qtbot.mouseClick(canvas, button, pos=QPoint(2, 2))
    assert samples == [(1, 1)] and not editor.session.dirty


@pytest.mark.parametrize("name", ["canvas", "preview"])
def test_right_pan(editor, qtbot, monkeypatch, name):
    view = getattr(editor, name)
    view.zoom = 32 if name == "canvas" else 2
    view.zoomed.emit(view.zoom)
    assert all(b.isVisible() for b in view.bars)
    calls = []
    if name == "preview":
        monkeypatch.setattr(view, "show_candidates", calls.append)
    else:
        view.picked.connect(calls.append)
    origin = view.rect().center()
    button = Qt.MouseButton.RightButton
    start = [b.value() for b in view.bars]
    qtbot.mousePress(view, button, pos=origin)
    qtbot.mouseMove(view, origin+QPoint(15, 0))
    assert [b.value() for b in view.bars] == start and not calls
    qtbot.mouseMove(view, origin+QPoint(16, 0))
    assert view.offset_x == start[0]-16
    qtbot.mouseRelease(view, button, pos=origin)
    assert [b.value() for b in view.bars] == start and not calls
    view.bars[1].hide()
    qtbot.mousePress(view, button, pos=origin)
    qtbot.mouseRelease(view, button, pos=origin+QPoint(12, 12))
    assert (view.offset_x, view.offset_y) == (start[0]-12, start[1])
    assert not calls and not editor.session.dirty
    if name == "preview":
        qtbot.mousePress(view, button, pos=origin)
        assert not calls
        qtbot.mouseRelease(view, button, pos=origin+QPoint(15, 0))
        assert not calls                                 # ダブルクリックと区別できるまで待つ
        qtbot.waitUntil(lambda: bool(calls), timeout=3000)
        assert calls[0].toPoint() == origin


@pytest.mark.parametrize("name", ["canvas", "preview"])
def test_right_pan_cursor(editor, qtbot, name):
    view = getattr(editor, name)
    button, origin = Qt.MouseButton.RightButton, view.rect().center()
    for scroll in (True, False):
        view.zoom = (32 if name == "canvas" else 2) if scroll else .25
        view.zoomed.emit(view.zoom)
        assert any(not b.isHidden() for b in view.bars) == scroll
        qtbot.mousePress(view, button, pos=origin)
        qtbot.mouseMove(view, origin+QPoint(15, 0))
        assert view.cursor().shape() == Qt.CursorShape.ArrowCursor
        qtbot.mouseMove(view, origin+QPoint(20, 0))
        wanted = Qt.CursorShape.ClosedHandCursor if scroll else Qt.CursorShape.ArrowCursor
        assert view.cursor().shape() == wanted
        qtbot.mouseRelease(view, button, pos=origin+QPoint(20, 0))
        assert view.cursor().shape() == Qt.CursorShape.ArrowCursor
    view.zoom = 32 if name == "canvas" else 2
    view.zoomed.emit(view.zoom)
    qtbot.mousePress(view, button, pos=origin)
    qtbot.mouseMove(view, origin+QPoint(20, 0))
    view.cancel()
    assert view.cursor().shape() == Qt.CursorShape.ArrowCursor


def test_right_double_click_shows_all(editor, qtbot, monkeypatch):
    p = editor.preview
    button, origin = Qt.MouseButton.RightButton, p.rect().center()
    calls = []

    def double_click():
        # ウィジェットへ直接送ると最初のクリックが省かれるため、窓を通して実際と同じ順に送る
        window = editor.windowHandle()
        QTest.mouseDClick(window, button, Qt.KeyboardModifier.NoModifier, p.mapTo(editor, origin))

    monkeypatch.setattr(p, "show_candidates", calls.append)
    p.zoom_to("image")
    wanted = p.zoom, p.offset_x, p.offset_y
    p.zoom_at(2)
    assert p.scrollable() and (p.zoom, p.offset_x, p.offset_y) != wanted
    double_click()
    assert (p.zoom, p.offset_x, p.offset_y) == wanted
    qtbot.wait(QApplication.doubleClickInterval()+100)
    assert not calls and p.right_pan is None and not editor.session.dirty
    p.zoom_at(.25)
    assert not p.scrollable()
    qtbot.mouseClick(p, button, pos=origin)               # はみ出していなければ待たない
    assert len(calls) == 1
    double_click()
    assert p.zoom == .25


def test_right_click_deselects(editor, qtbot):
    canvas = editor.canvas
    canvas.zoom_to(1)
    origin = canvas.area().topLeft()+QPoint(1, 1)
    button = Qt.MouseButton.RightButton
    picked = []
    canvas.picked.connect(picked.append)
    for pos in (origin, QPoint(2, 2)):                    # 画像の中と外
        canvas.selection = dict(x=0, y=0, width=4, height=4)
        qtbot.mouseClick(canvas, button, pos=pos)
        assert canvas.selection is None and not picked
    qtbot.mouseClick(canvas, button, pos=origin)
    assert len(picked) == 1 and not editor.session.dirty
    canvas.selection = dict(x=0, y=0, width=4, height=4)
    qtbot.mousePress(canvas, button, pos=origin)
    qtbot.mouseRelease(canvas, button, pos=origin+QPoint(30, 0))
    assert canvas.selection                               # ドラッグでは解除しない
    qtbot.keyClick(canvas, Qt.Key.Key_Right)
    assert canvas.floating is not None
    moved = canvas.session.view().copy()
    qtbot.mouseClick(canvas, button, pos=origin)
    assert canvas.selection is canvas.floating is None and len(picked) == 1
    assert (canvas.session.pixels == moved).all()         # 動かした絵は確定する


def test_cycle(editor, qtbot):
    p = editor.preview
    p.bars[0].setValue(p.bars[0].minimum())
    p.bars[1].setValue(p.bars[1].maximum())
    y = p.height()-5
    click = lambda x: qtbot.mouseClick(p, Qt.MouseButton.LeftButton, pos=QPoint(x, y))
    click(3)
    assert editor.session.selected == "Head"
    click(19)
    assert editor.session.selected == "RHand"
    click(2)
    assert editor.session.selected == "RArm"
    click(4)
    click(40)
    assert editor.session.selected is None
    click(4)
    assert editor.session.selected == "Head"
    editor.operate(dict(type="SetElement", elementId="Head", values=dict(visible=False)))
    click(4)
    assert editor.session.selected == "RHand"
    editor.operate(dict(type="LockElement", elementId="RHand"))
    click(4)
    assert editor.session.selected == "RArm"


@pytest.mark.parametrize("zoom", [1, 2])
def test_drag(editor, qtbot, zoom):
    p = editor.preview
    p.zoom_at(zoom)
    p.bars[0].setValue(p.bars[0].minimum())
    p.bars[1].setValue(p.bars[1].maximum())
    start = QPoint(4, p.height()-4)
    button = Qt.MouseButton.LeftButton
    for dx in (15, 16):
        qtbot.mousePress(p, button, pos=start)
        qtbot.mouseRelease(p, button, pos=start+QPoint(dx, 0))
        if dx == 15:
            assert not editor.session.dirty and editor.session.selected == "Head"
    assert editor.session.doc.nodes["Head"]["position"]["x"] == 16/zoom
    assert editor.session.selected == "Head"
    editor.undo()
    assert not editor.session.dirty


def test_tabs(editor, qtbot):
    assert editor.load("Pair")
    assert editor.load("pair")
    assert editor.tabs.count() == 2
    s = editor.session
    s.stage(1, 2, "#FFFF0000")
    s.commit()
    editor.refresh()
    assert s.doc.images["Glove"][2, 1].tolist() == [255, 0, 0, 255]
    assert editor.load("Other/Pair")
    assert editor.session.pixels[2, 1].tolist() == [0, 0, 255, 255]
    editor.load("Pair")
    editor.undo()
    assert not s.dirty
    for i in (2, 3, 1):
        editor.layout_mode(i)
        assert editor.canvas.isVisible() == (i != 3)
    editor.close_tab(2)
    assert editor.tabs.count() == 2


def test_stale(editor, qtbot, monkeypatch):
    p = editor.preview
    qtbot.waitUntil(lambda: p.job is None)
    old = compute(*p.inputs())
    stale = Future()
    from sprite_master.gui import preview
    pool = preview._POOL
    calls = []

    class Controlled:
        def submit(self, fn, *args):
            calls.append(1)
            return stale if len(calls) == 1 else pool.submit(fn, *args)

    monkeypatch.setattr(preview, "_POOL", Controlled())
    p.request()
    assert calls == []
    p.options["linear"] = True
    p.request()
    assert len(calls) == 1
    editor.load("Pair")
    editor.session.stage(1, 2, "#FFFF0000")
    editor.session.commit()
    editor.refresh()
    stale.set_result(old)
    qtbot.waitUntil(lambda: p.job is None, timeout=5000)
    assert p.cache[1].doc is editor.session.doc
    assert p.cache[2][-6, 1].tolist() == [255, 0, 0, 255]
    assert (p.cache[2] == p.frame()).all()
    editor.undo()
    qtbot.waitUntil(lambda: p.job is None)
    assert p.cache[2][-6, 1].tolist() == [255]*4
    editor.operate(dict(type="SetElement", elementId="LHand", values=dict(visible=False)))
    qtbot.waitUntil(lambda: p.job is None)
    assert not p.cache[2][-6, 1].any()


def test_gui_order(editor, tmp_path):
    editor.select("RHand")
    editor.inspector.fields["priority", None].setValue(-1)
    editor.inspector.commit()
    assert editor.save()
    expected = ["Head", "RArm", "RHand", "LHand", "LArm", "Body"]
    assert cli(tmp_path, "order", "Tree")["elementIds"] == expected
    assert cli(tmp_path, "hit", "Tree", "--point", "2,2")["elementIds"] == expected
    editor.close_tab(0)
    assert editor.load("Tree")
    assert editor.session.doc.nodes["RHand"]["priority"] == -1


def test_cli_pair(tmp_path, qtbot):
    shutil.copytree(REF / "Pair", tmp_path / "Pair")
    args = ("apply", "Pair", "--input", "-")
    raw = ops(dict(type="MakeImageUnique", elementId="RHand", newName="Right"))
    plan = cli(tmp_path, *args, "--dry-run", raw=raw)
    assert plan["changedPixels"] == 64
    cli(tmp_path, *args, "--expect-revision", plan["revision"],
        "--expect-operation-hash", plan["operationHash"], raw=raw)
    with Storage(tmp_path).editor() as storage:
        win = Window(storage)
        qtbot.addWidget(win, before_close_func=lambda w: setattr(w, "session", None))
        win.load("Pair")
        win.select("RHand")
        win.session.stage(1, 2, "#FFFF0000")
        win.session.commit()
        assert win.save()
        win.close()
        doc = storage.read("Pair")
        assert (doc.images["Glove"] == 255).all()
        expected = doc.images["Glove"].copy()
        expected[2, 1] = [255, 0, 0, 255]
        assert (doc.images["Right"] == expected).all()
