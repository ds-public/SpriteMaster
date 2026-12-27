"""描画色の欄の表示、パレットの選択、画像の大きさの入力を確認する。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from sprite_master.gui.asking import InputDialog
from sprite_master.adapters.storage import Storage
from sprite_master.gui import image_size
from sprite_master.gui.image_size import SizeDialog
from sprite_master.gui.tips import message
from test_p2 import work
from test_p3 import CREATE
from test_p3_gui import window

NEW = dict(type="CreatePalette", palette="Fresh", maxColors=16, colors=[])


def test_colors_need_a_document(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        parts = win.swatch, win.color, win.binding, win.colors_grid
        assert all(w.isVisible() for w in parts)
        win.close_tab(0)
        assert win.session is None and not any(w.isVisible() for w in parts)
        win.load("Mini")
        assert all(w.isVisible() for w in parts)


def test_new_palette_can_be_chosen(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show_palettes()
        dialog = win.palette_window
        names = lambda: [win.binding.itemData(i) for i in range(win.binding.count())]
        assert names() == [None] and win.binding.currentText() == "パレット未指定"
        assert dialog.shared.execute([CREATE, NEW], lambda _: True)
        win.refresh()
        assert names() == [None, "BW", "Fresh"] and win.binding.currentIndex() == 0

        win.binding.activated.emit(1)
        assert win.session.doc.binding["name"] == "BW" and win.binding.currentData() == "BW"
        assert "制限なし" in win.binding.currentText() and "3/4" in win.binding.currentText() and list(win.colors_grid.bad) == [3]
        # 切り替えても、制限の方式は変えない
        win.operate(dict(type="SetPaletteBinding", palette="BW", mode="Warning"))
        win.binding.activated.emit(2)
        assert win.session.doc.binding["name"] == "Fresh" and win.session.doc.binding["mode"] == "Warning"
        assert "1/16" in win.binding.currentText() and len(win.colors_grid.bad) == 15
        steps = len(win.session.undo_stack)
        win.binding.activated.emit(2)
        assert len(win.session.undo_stack) == steps
        win.binding.activated.emit(0)
        assert win.session.doc.binding["name"] is None and win.binding.currentIndex() == 0

        dialog.hide()


def test_refused_choice_returns(work, qtbot, monkeypatch):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show_palettes()
        win.palette_window.shared.execute([CREATE], lambda _: True)
        win.refresh()
        monkeypatch.setattr(win, "operate", lambda op: False)
        win.binding.setCurrentIndex(1)
        win.binding.activated.emit(1)
        assert win.binding.currentIndex() == 0
        win.palette_window.hide()


def test_size_accepts_multiples_only(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        dialog = SizeDialog(win, "大きさ", (8, 8), (2048, 2048))
        qtbot.addWidget(dialog)
        dialog.show()
        dialog.activateWindow()
        qtbot.waitUntil(dialog.isActiveWindow)
        x, y = dialog.sides
        x.selectAll()
        qtbot.keyClicks(x, "a-1.3")
        assert x.lineEdit().text() == "13" and not dialog.done_button.isEnabled()
        assert "8 の倍数" in message(dialog.done_button)
        # Enter では直した値を見せるだけで、まだ決定しない
        qtbot.keyClick(x, Qt.Key.Key_Return)
        assert x.value() == 16 and dialog.isVisible() and dialog.done_button.isEnabled()
        x.selectAll()
        qtbot.keyClicks(x, "21")
        assert not dialog.done_button.isEnabled()
        qtbot.keyClick(x, Qt.Key.Key_Tab)
        assert x.lineEdit().text() == "24" and x.value() == 24 and dialog.done_button.isEnabled()
        x.selectAll()
        qtbot.keyClicks(x, "2049")
        assert x.lineEdit().text() == "204"
        x.setValue(32)
        y.selectAll()
        qtbot.keyClicks(y, "24")
        assert y.value() == 24 and dialog.done_button.isEnabled()
        qtbot.keyClick(y, Qt.Key.Key_Return)
        assert dialog.result() == QDialog.DialogCode.Accepted and dialog.values() == (32, 24)


def test_ratio(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        dialog = SizeDialog(win, "大きさ", (32, 16), (2048, 2048), ratio=True)
        qtbot.addWidget(dialog)
        x, y = dialog.sides
        x.setValue(64)
        assert dialog.values() == (64, 32)
        y.setValue(8)
        assert dialog.values() == (16, 8)
        dialog.ratio.setChecked(False)
        x.setValue(40)
        assert dialog.values() == (40, 8)


def test_new_image(work, qtbot, monkeypatch):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        monkeypatch.setattr(InputDialog, "getText", lambda *_, **__: ("Fresh", True))

        def choose(dialog):
            dialog.sides[0].setValue(24)
            return QDialog.DialogCode.Accepted
        monkeypatch.setattr(image_size.SizeDialog, "exec", choose)
        win.image_action("CreateImage")
        assert win.session.image == "Fresh" and win.session.pixels.shape == (8, 24, 4)
        monkeypatch.setattr(image_size.SizeDialog, "exec", lambda _: 0)
        steps = len(win.session.undo_stack)
        win.image_action("ResizeCanvas")
        assert len(win.session.undo_stack) == steps


def test_resize_choices_are_japanese(work, qtbot, monkeypatch):
    from sprite_master.gui import tools
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        shown, done, picks = [], [], iter(["右下", "バイリニア（なめらか）"])
        monkeypatch.setattr(tools, "ask_size", lambda *_, **__: (16, 16))
        monkeypatch.setattr(tools, "ask", lambda title, parent, values: shown.append(values) or next(picks))
        monkeypatch.setattr(win, "operate", lambda op: done.append(op))
        win.image_action("ResizeCanvas")
        win.image_action("ResizeImage")
        assert len(shown[0]) == 9 and shown[0][0] == "中央" and shown[1][0] == "最近傍法（くっきり）"
        assert done[0]["align"] == "BottomRight" and done[1]["filter"] == "Bilinear"
