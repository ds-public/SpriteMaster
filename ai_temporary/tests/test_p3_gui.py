"""G03 と P3 の GUI / CLI 往復を個別のプロジェクトフォルダで確認する。"""

from PySide6.QtCore import QPoint, Qt

from sprite_master.adapters.storage import Storage
from sprite_master.gui.window import Window
from test_p2 import work, ops
from test_p3 import CREATE, BIND, BLACK, WHITE, cli


def leave(win):
    """試験の後片付けで、未保存の確認画面を出さずに閉じる。"""
    win.session = None
    win.may_close_project = lambda: True


def window(storage, qtbot):
    win = Window(storage)
    qtbot.addWidget(win, before_close_func=leave)
    assert win.load("Mini")
    win.show()
    qtbot.waitUntil(win.isVisible)
    return win


def test_g03(qtbot, work):
    with Storage(work).editor() as storage:
        win = window(storage, qtbot)
        canvas = win.canvas
        win.tools.setCurrentIndex(4)
        for i in (2, 3, 2):
            win.layout_mode(i)
            assert canvas.tool == "Line" and win.session.image == "Dot"
        win.load("Other/Pair")
        canvas.command("All")
        canvas.command("Copy")
        win.close_tab(1)
        canvas.command("Paste")
        assert canvas.frame()[2, 1].tolist() == [0, 0, 255, 255]
        win.cancel()
        assert not win.session.entries() and not win.session.pixels.any()
        canvas.command("Paste")
        assert win.ready()
        assert win.session.dirty and len(win.session.entries()) == 1
        win.color.setText("#bad")
        assert not win.save()
        assert not storage.read("Mini").images["Dot"].any()
        win.cancel()
        p = win.preview
        size = p.inputs()[1]
        p.zoom = 2
        p.zoomed.emit(2)
        bars = p.bars
        bars[0].setValue(8)
        assert p.logical(p.screen((10, 7))).tolist() == [10, 7]
        assert size == p.inputs()[1]
        win.undo()
        assert not win.session.dirty
        win.close()


def test_roundtrip(work, qtbot):
    with Storage(work).editor() as storage:
        win = window(storage, qtbot)
        win.show_palettes()
        dialog = win.palette_window
        assert dialog.shared.execute([CREATE], lambda _: True)
        dialog.reload("BW")
        dialog.select(2)
        assert win.canvas.pen == WHITE
        dialog.hide()
        win.operate(BIND)
        c = win.canvas
        pos = c.area().topLeft()+QPoint(3, 3)
        qtbot.mouseClick(c, Qt.MouseButton.LeftButton, pos=pos)
        assert win.save()
        assert cli(work, "colors", "Mini")["colors"][-1] == dict(color=WHITE, count=1)
        assert cli(work, "palette", "BW")["palette"]["colors"][2]["color"] == WHITE
        win.close()
    args = "apply", "Mini", "--input", "-"
    raw = ops(dict(type="DrawIndexedMap", image="Dot", palette="BW", indices=[[1]]))
    dry = cli(work, *args, "--dry-run", raw=raw)
    cli(work, *args, "--expect-revision", dry["revision"], "--expect-operation-hash",
        dry["operationHash"], raw=raw)
    with Storage(work).editor() as storage:
        win = window(storage, qtbot)
        assert not win.session.dirty and win.session.pixels[0, 0].tolist() == [0, 0, 0, 255]
        assert win.binding.currentData() == "BW" and win.colors_grid.entries[1][1] == BLACK
        win.close()


def test_first_image(work, qtbot):
    with Storage(work).editor() as storage:
        win = window(storage, qtbot)
        with storage.access(write=True, owned=True):
            storage.create(storage.blank("Empty"))
        win.load("Empty")
        win.operate(dict(type="AddElement", element=dict(id="Body")))
        win.operate(dict(type="CreateImage", image="Body", width=96, height=80))
        win.image_selected(0)
        win.assign()
        win.canvas.command(-90)
        assert win.session.pixels.shape == (96, 80, 4)
        assert win.session.doc.nodes["Body"]["size"] == dict(width=96, height=80)
        assert win.save()
        assert storage.read("Empty").images["Body"].shape == (96, 80, 4)
        win.close()
