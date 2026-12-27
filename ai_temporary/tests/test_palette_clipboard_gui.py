"""共通パレットの升目での、コピー、貼り付け、切り取り、複製、削除を確認する。"""

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sprite_master.adapters.storage import Storage
from sprite_master.core.palettes import CLEAR
from test_p2 import work
from test_p3_gui import window

RED, BLUE = "#FFFF0000", "#FF0000FF"
CTRL = Qt.KeyboardModifier.ControlModifier


class Screen:
    def __init__(self, win, monkeypatch):
        self.win, self.dialog, self.where = win, win.palette_window, None
        monkeypatch.setattr(self.dialog.grid, "hovered", lambda: self.where)

    def press(self, key, where, focus=None, modifier=CTRL):
        self.where = where
        target = focus or self.dialog.grid
        target.setFocus()
        QTest.keyClick(target, key, modifier)

    @property
    def colors(self):
        return [e["color"] for e in self.dialog.shared.current[self.dialog.selected]["colors"]]

    def menu(self, index):
        return {a.text().split("\t")[0]: a for a in self.dialog.build_menu(index).actions()}


@pytest.fixture
def screen(work, qtbot, monkeypatch):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show_palettes()
        dialog = win.palette_window
        for key in ("A", "B"):
            assert dialog.shared.execute([dict(type="CreatePalette", palette=key, maxColors=4, colors=[
                dict(name="", color=CLEAR), dict(name="赤", color=RED)])], lambda _: True)
        dialog.reload("A")
        dialog.activateWindow()
        qtbot.waitUntil(dialog.isActiveWindow)
        monkeypatch.setattr(win, "may_close", lambda *a: True)
        yield Screen(win, monkeypatch)


def test_menu(screen):
    enabled = lambda i: [a.isEnabled() for a in screen.menu(i).values()]
    assert list(screen.menu(1)) == ["コピー", "貼り付け", "切り取り"]
    assert enabled(0) == enabled(2) == [False]*3 and enabled(1) == [True, False, True]
    screen.menu(1)["コピー"].trigger()
    assert enabled(0) == [False]*3 and enabled(1) == [True]*3
    assert enabled(2) == [False, True, False]          # 色のない枠には、貼り付けだけできる
    screen.menu(2)["貼り付け"].trigger()
    assert screen.colors == [CLEAR, RED, RED, CLEAR] and list(screen.dialog.grid.bad) == [2, 3]
    assert enabled(2) == [True]*3                      # 同じ色で × が付いた枠には、色がある
    screen.menu(2)["切り取り"].trigger()
    assert screen.colors == [CLEAR, RED, CLEAR, CLEAR]


def test_right_click_opens_the_menu(screen, monkeypatch):
    opened, grid = [], screen.dialog.grid
    monkeypatch.setattr(grid, "menu", lambda i, where: opened.append(i))
    for point in (grid.box(1).center(), QPoint(grid.width()+5, 5)):
        QApplication.sendEvent(grid, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, grid.mapToGlobal(point)))
    assert opened == [1]


def test_copy_and_paste_keys(screen):
    dialog = screen.dialog
    screen.press(Qt.Key.Key_V, 2)
    assert screen.colors[2] == CLEAR and "コピーしてください" in dialog.report.text()
    screen.press(Qt.Key.Key_C, 2)                      # 色のない枠はコピーしない
    screen.press(Qt.Key.Key_C, None)
    assert dialog.copied is None
    screen.press(Qt.Key.Key_C, 1)
    assert dialog.copied == RED
    screen.press(Qt.Key.Key_V, 0)
    assert screen.colors == [CLEAR, RED, CLEAR, CLEAR]
    screen.press(Qt.Key.Key_V, 3)
    assert screen.colors == [CLEAR, RED, CLEAR, RED] and dialog.index == 3 and 3 in dialog.grid.bad
    dialog.change("undo")
    assert screen.colors == [CLEAR, RED, CLEAR, CLEAR]
    assert dialog.shared.execute([dict(type="SetPaletteColor", palette="B", colorIndex=1, color=BLUE)], lambda _: True)
    dialog.reload("B")
    screen.press(Qt.Key.Key_V, 1)                      # 別のパレットへ。色名は残す
    assert dialog.shared.current["B"]["colors"][1] == dict(name="赤", color=RED)


def test_cut_and_duplicate_keys(screen):
    dialog = screen.dialog
    screen.press(Qt.Key.Key_D, 1)
    assert screen.colors == [CLEAR, RED, RED, CLEAR] and dialog.index == 2
    screen.press(Qt.Key.Key_X, 1)
    assert screen.colors == [CLEAR, CLEAR, RED, CLEAR] and dialog.copied == RED
    screen.press(Qt.Key.Key_D, 2)
    screen.press(Qt.Key.Key_D, 3)                      # 後ろに空きがなければ、先頭から探す
    assert screen.colors == [CLEAR, RED, RED, RED]
    screen.press(Qt.Key.Key_D, 1)
    assert screen.colors == [CLEAR, RED, RED, RED] and "空きがありません" in dialog.report.text()


def test_delete_prefers_the_pointer(screen):
    dialog, none = screen.dialog, Qt.KeyboardModifier.NoModifier
    screen.press(Qt.Key.Key_D, 1)
    screen.press(Qt.Key.Key_D, 2)
    dialog.select(1)
    screen.press(Qt.Key.Key_Delete, 2, modifier=none)
    assert screen.colors == [CLEAR, RED, CLEAR, RED]
    screen.press(Qt.Key.Key_Delete, 2, modifier=none)  # 色のない枠の上では、選択中の色も消さない
    screen.press(Qt.Key.Key_Delete, 0, modifier=none)
    assert screen.colors == [CLEAR, RED, CLEAR, RED]
    screen.press(Qt.Key.Key_Delete, None, modifier=none)
    assert screen.colors == [CLEAR, CLEAR, CLEAR, RED]


def test_text_fields_keep_their_keys(screen):
    dialog, none = screen.dialog, Qt.KeyboardModifier.NoModifier
    dialog.select(1)
    dialog.name.setCursorPosition(0)
    screen.press(Qt.Key.Key_Delete, None, dialog.name, none)
    assert dialog.name.text() == "" and screen.colors[1] == RED
    dialog.name.undo()
    for field in (dialog.hex, dialog.values[0][0]):    # マウスが色の上にあれば、色の操作になる
        dialog.copied = None
        screen.press(Qt.Key.Key_C, 1, field)
        assert dialog.copied == RED
