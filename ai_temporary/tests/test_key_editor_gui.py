"""タイムライン右下の、キーの値を入力する欄を確認する。"""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QMessageBox

from sprite_master.adapters.storage import Storage
from sprite_master.gui.timeline import ACTIVE
from test_p2 import work
from test_p3_gui import window


@pytest.fixture
def win(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        assert win.operate(dict(type="CreateAnimation", animation="Move"))
        win.session.show_animation("Move")
        win.refresh()
        win.inspector.integer_snap.setChecked(False)
        yield win
        win.timeline.editor.timer.stop()


def cell(win, prop, frame):
    panel = win.timeline
    index = panel.model.index(panel.model.rows.index(("Dot", prop)), frame)
    panel.grid.setCurrentIndex(index)
    panel.pick(index)
    return panel.editor


def keys(win, prop):
    rows = win.session.doc.animations["Move"]["tracks"]
    return next((r for r in rows if r["elementId"] == "Dot"), {}).get(prop, [])


def test_draft_then_add_then_immediate(win):
    panel = win.timeline
    e = cell(win, "position", 10)
    assert panel.add_key.isEnabled() and not panel.remove_keys.isEnabled()
    e.numbers["position", "x"].setValue(12.5)
    e.numbers["position", "y"].setValue(-3)
    e.finish()
    assert keys(win, "position") == []              # 追加するまでは反映しない
    win.refresh()
    assert e.numbers["position", "x"].value() == 12.5
    panel.add_key.click()
    assert keys(win, "position") == [dict(frame=10, x=12.5, y=-3, ease="Linear")]
    assert panel.location() == ("Dot", "position") and not panel.add_key.isEnabled()
    e.numbers["position", "x"].setValue(20)
    e.finish()
    e.ease.setCurrentText("InQuad")
    e.edited()
    assert keys(win, "position") == [dict(frame=10, x=20, y=-3, ease="InQuad")]
    count = len(win.session.undo_stack)
    e.finish()
    assert len(win.session.undo_stack) == count     # 同じ値では履歴を増やさない
    panel.remove_keys.click()
    assert keys(win, "position") == [] and panel.add_key.isEnabled()
    # 別のマスへ移ると、使わなかった値は消える
    e.numbers["position", "x"].setValue(99)
    e.finish()
    cell(win, "position", 11)
    cell(win, "position", 10)
    assert e.numbers["position", "x"].value() != 99


def test_typing_is_applied_without_enter(win, qtbot):
    cell(win, "scale", 5)
    win.timeline.add_key.click()
    e = win.timeline.editor
    spin = e.numbers["scale", None]
    spin.setFocus()
    spin.selectAll()
    qtbot.keyClicks(spin, "-1.5")                   # 負の符号は受け付けない
    qtbot.waitUntil(lambda: keys(win, "scale")[0]["value"] == 1.5, timeout=2000)
    assert spin.text().startswith("1.5")
    spin.setValue(2)
    assert win.ready() and keys(win, "scale")[0]["value"] == 2      # 保存などの前にも確定する


def test_each_field(win):
    panel, e = win.timeline, win.timeline.editor
    cell(win, "rotation", 3)
    e.numbers["rotation", None].setValue(-12.3456)
    e.direction.setCurrentIndex(2)
    panel.add_key.click()
    assert keys(win, "rotation") == [dict(frame=3, value=-12.3456, ease="Linear", direction=-1)]
    e.direction.setCurrentIndex(1)
    e.edited()
    assert keys(win, "rotation")[0]["direction"] == 1 and panel.location()[1] == "rotation"
    cell(win, "size", 3)
    e.numbers["size", "width"].setValue(-5)         # 範囲外は 0 になる
    e.numbers["size", "height"].setValue(24)
    panel.add_key.click()
    assert keys(win, "size") == [dict(frame=3, width=0, height=24, ease="Step")]
    cell(win, "priority", 3)
    e.numbers["priority", None].setValue(-7)
    panel.add_key.click()
    value = keys(win, "priority")[0]["value"]
    assert value == -7 and type(value) is int
    for prop in ("visible", "flipX", "flipY"):
        cell(win, prop, 3)
        panel.add_key.click()
        before = keys(win, prop)[0]["value"]
        e.checks[prop].click()
        assert keys(win, prop)[0]["value"] is (not before)
    cell(win, "image", 3)
    names = [e.image.itemText(i) for i in range(e.image.count())]
    assert names == ["画像なし", *sorted(win.session.doc.images)]
    panel.add_key.click()
    e.image.setCurrentIndex(0)
    e.edited()
    assert keys(win, "image") == [dict(frame=3, value=None)]


def test_color(win):
    panel, e = win.timeline, win.timeline.editor
    cell(win, "color", 4)
    panel.add_key.click()
    e.hex.setText("#00ff00")
    e.from_hex()
    assert keys(win, "color")[0]["value"] == "#FF00FF00" and e.swatch.color == "#FF00FF00"
    e.hex.setText("#bad")
    e.from_hex()
    assert e.hex.text() == "#FF00FF00" and win.statusBar().errors
    picker = e.picker()
    picker.channels.rows[3][0].setValue(0x80)
    picker.flush()
    assert keys(win, "color")[0]["value"] == "#8000FF00"
    picker.channels.rows[0][0].setValue(16)
    picker.accept()                                 # 閉じるときも確定する
    assert keys(win, "color")[0]["value"] == "#8010FF00" and e.hex.text() == "#8010FF00"


def test_selected_parameter_is_orange(win):
    panel = win.timeline
    for prop in ("position", "rotation"):
        for frame in (0, 6):
            cell(win, prop, frame)
            panel.add_key.click()

    def shade(prop, frame):
        index = panel.model.index(panel.model.rows.index(("Dot", prop)), frame)
        return panel.model.data(index, Qt.ItemDataRole.ForegroundRole)

    assert shade("rotation", 0) == shade("rotation", 6) == QColor(ACTIVE)
    assert shade("position", 0) != QColor(ACTIVE)
    cell(win, "position", 0)
    assert shade("position", 6) == QColor(ACTIVE) and shade("rotation", 0) != QColor(ACTIVE)


def test_seek_and_playback(win, monkeypatch):
    panel = win.timeline
    for frame in (0, 20):
        cell(win, "position", frame)
        panel.add_key.click()
    panel.seek(5)
    # 欄に出ている時刻にキーがなければ、別の時刻のキーを消さない
    assert panel.grid.currentIndex().column() == 5 and not panel.remove_keys.isEnabled()
    panel.run("play")
    assert win.session.playing and not panel.add_key.isEnabled()
    assert not panel.editor.numbers["position", "x"].isEnabled()
    panel.run("play")
    assert panel.editor.numbers["position", "x"].isEnabled()
    panel.grid.selectAll()
    assert panel.remove_keys.text() == "キーを削除（2 個）"
